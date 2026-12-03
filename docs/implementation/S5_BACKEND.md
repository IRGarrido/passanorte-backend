# S5 — Cupons, resgate e validação por parceiro

Implementação incremental de backend sobre a S4, verificada em 2026-11-28. As tarefas S5.1–S5.5 estão implementadas. O aceite de React/Android, câmera, leitura de QR e digitação nos clientes permanece em P4; este registro não declara homologação dos clientes nem aceite integral de M2.

## Contrato

Todos os caminhos abaixo usam o prefixo `/api/v1` e JWT pelo Kong. O Swagger de Benefícios é `/docs/benefits` em desenvolvimento.

| Operação | Endpoint e permissão |
| --- | --- |
| Criar cupom | `POST /coupons`, administrador. Campos obrigatórios: `partner_id`, `title`, `benefit`, `conditions`, `cost` e `availability`. Custo e disponibilidade inicial são inteiros ≥ 1. O parceiro deve estar ativo; nome e CNPJ são resolvidos no cadastro de parceiros. |
| Editar/desativar | `PATCH /coupons/{id}` e `DELETE /coupons/{id}`, administrador. PATCH de disponibilidade define o saldo absoluto restante, ≥ 1; resgates podem reduzi-lo a zero. Desativação é lógica. O parceiro de um cupom não pode ser trocado: crie outro cupom. |
| Gestão do catálogo | `GET /admin/coupons`, administrador, incluindo inativos. `GET /coupons/{id}` permite administrador ou turista; turistas só veem cupom e parceiro ativos. |
| Catálogo do turista | `GET /coupons`, turista. Inclui parceiro/CNPJ, custo, condições, disponibilidade, `already_redeemed` e `redeemable`. Esgotados continuam visíveis; inativos saem do catálogo. |
| Resgate | `POST /coupons/{id}/redemptions`, turista, sem corpo. Header `Idempotency-Key` obrigatório, 1–128 caracteres alfanuméricos ou `._:-`. Retorna `201`; retry da mesma operação retorna `200`, sem novo débito. Chave reutilizada para outro cupom retorna `409`. |
| Meus cupons | `GET /me/coupons`, somente do turista autenticado. Inclui código textual, `qr_svg` com o mesmo código, snapshot do benefício/condições/parceiro, custo de emissão, `status` (`available`/`used`), emissão, data de uso e validador. |
| Validação | `POST /coupon-validations`, corpo `{"code":"..."}`. Administrador ou fornecedor do parceiro vigente. Aceita o código textual ou conteúdo lido do QR, normalizando maiúsculas. Retorna uso, ator e instante. Não retorna dados pessoais do turista. |
| Saldo | `GET /me/balance`, contrato da S4 preservado. `balance_after` no resgate é o saldo histórico após aquela emissão; use esta consulta para saldo atual. |

Erros distinguem `insufficient_balance`, `sold_out`, `inactive_coupon`, `already_redeemed`, `idempotency_conflict` e `already_used` (`409`), `invalid_code` (`404`), `wrong_partner`, `inactive_validator` e `inactive_partner` na validação (`403`). Ausência do Auth retorna `503`, sem registrar uso. Somente administradores gerenciam cupons; fornecedores têm apenas validação.

## Consistência e D04

O resgate bloqueia carteira → parceiro → cupom. Edição e validação respeitam a ordem parceiro → cupom/resgate. A transação grava disponibilidade, emissão, débito imutável, auditoria e outbox. Constraints asseguram disponibilidade não negativa, custo positivo, código único, um resgate por turista/cupom e uma operação por turista/chave. Vinte requisições concorrentes não compartilham uma sessão SQLAlchemy.

O código tem 128 bits aleatórios (`secrets.token_hex`), em 32 caracteres alfanuméricos. O QR SVG é gerado localmente com Segno; o código não é enviado a terceiros. Alterar custo, título, benefício ou condições não modifica o snapshot dos emitidos. Repetir uma chave após edição/desativação recupera a emissão original. A situação de uso retornada é a atual, mesmo no retry.

**D04 aprovada pelo usuário em 2026-11-28:** cupom desativado não admite novo resgate, mas preserva o uso dos já emitidos. Parceiro inativo também bloqueia novas emissões; somente administrador pode validar seus cupons emitidos. Fornecedor inativo nunca valida. Benefícios consulta `/internal/panel-users/{id}` no Auth em cada validação; `partner_id` no corpo é rejeitado e o vínculo do JWT não é usado como autoridade. APIs internas exigem autenticação interna e não são publicadas no Kong/OpenAPI.

Eventos `guarana.debited`, `coupon.redeemed` e `coupon.validated` usam envelope versão 1, com IDs, instante original e dimensões mínimas. Débito tem `amount` positivo como magnitude; o lançamento no ledger é negativo. Código/QR não entram nos eventos ou na auditoria. As filas duráveis `passanorte.insights.<evento>` retêm os eventos até os consumidores da S6; ainda não há projeção analítica ou notificação transacional nova nesta sprint. O relay usa confirmação do broker; indisponibilidade mantém a outbox e não desfaz um resgate confirmado.

## Migração e mudança de contrato

`20261128_benefits_s5` cria `benefits.coupons` e `benefits.redemptions`. `20261128_gamification_s5` renomeia as tabelas históricas para `legacy_prizes`, `legacy_badges` e `legacy_redeem_codes`, preservando linhas e referências. O runtime perde todos os privilégios nessas tabelas; ledger e auditoria continuam sem UPDATE/DELETE. Os modelos de brindes foram retirados do código ativo.

`/prizes`, `/redeem-codes` e o contrato de validação de brindes permanecem removidos (404). Códigos antigos não são convertidos em cupons e não geram débitos/créditos. A coluna histórica `catalog.routes.prize_id`, fora do modelo e da API atuais, continua preservada para rastreabilidade da migração anterior.

Antes de atualizar produção, faça backup consistente do banco e registre as revisões Alembic. Execute as migrations antes das novas APIs. Para recuperação, interrompa escritas, restaure o backup coordenado e a versão anterior da aplicação; não apague resgates ou ledger. O downgrade de Benefícios recusa descarte de registros econômicos. A renomeação do arquivo legado é reversível pelo migrator, mas não substitui a restauração coordenada.

## Evidências e reprodução

| Tarefa / aceite | Evidência |
| --- | --- |
| S5.1 — RF10, RN14/RN16 | CRUD, campos estritos, parceiro ativo, snapshot e desativação: `tests/contract/test_coupons_s5.py`. |
| S5.2 — RF34/RF36/RF38 | Catálogo, indicação de resgatado/esgotado, saldo, isolamento de proprietário e QR: contratos e `scripts/smoke_s5.py`. |
| S5.3 — RF37, RN13/RN15/RN17/RN27, AC1/AC2 | 20 turistas disputam uma unidade: 1 resposta 201, 19 respostas 409; um débito/código, disponibilidade zero, saldos não negativos. Retry retorna 200. PostgreSQL também confirma 20 retries simultâneos e disputa de dois cupons pelo último guaraná. |
| S5.4 — RF11, RN18/RN19, AC3 | Duas validações: 1 resposta 200 e 1 resposta 409. Troca de parceiro no Auth recusa o token anterior; admin valida parceiro inativo; fornecedor inativo/falha do Auth recusados. |
| S5.5 | Ensaio em banco isolado, importação do legado com códigos/badges, upgrade e verificação dos arquivos e privilégios. Sem conversão econômica de brindes. |
| AC4 | Jornada HTTPS/Kong com cadastro/login, check-in, crédito confirmado, resgate, consulta e uso. |
| RNF08/RNF16/RNF17 | Rollback injetado antes da outbox não deixa débito, redução de disponibilidade, resgate ou auditoria. Runtime não altera ledger/auditoria nem lê Auth. RabbitMQ interrompido e reiniciado: eventos persistidos e posteriormente entregues às filas duráveis. |

Validação local: **151 testes passaram**, Ruff sem erros e mypy sem erros em 130 arquivos. A suíte em SQLite verifica contratos, sem substituir os ensaios de locks e privilégios no PostgreSQL. O aviso de depreciação Starlette/httpx já existente não impede os testes. Os scripts criam dados fictícios na stack de desenvolvimento; o ensaio de migração usa projeto/volume isolados.

Referências da última jornada Kong: cupom `c00e345b-a12d-48fa-8555-3eefd9d828ba`, resgate concorrente `80ae10a1-ff7a-4105-bc01-9002b9fc85e3` e validação administrativa D04 `8281a466-f675-4b1e-8306-0113dac55654`. São IDs de dados sintéticos locais para consulta da auditoria, não códigos de utilização.

```powershell
uv run --frozen ruff check src tests scripts
uv run --frozen mypy src
uv run --frozen pytest -q
docker compose --env-file .env.example up --build -d --wait --wait-timeout 180
docker compose --env-file .env.example up -d --no-deps --force-recreate --wait kong
uv run --frozen python scripts/smoke_s5.py
Get-Content -Raw scripts/verify_s5_transactions.py | docker compose --env-file .env.example exec -T benefits python -
& "C:\Program Files\Git\bin\bash.exe" scripts/verify_s2_migration.sh --s5
```

Para reproduzir a falha do broker, pare apenas `rabbitmq`, execute `verify_s5_transactions.py` e reinicie `rabbitmq` em um bloco `finally`. Confirme a recuperação em `benefits.outbox` e nas três filas acima. Não interrompa serviços de produção para esse ensaio.

Arquivos principais: `benefits/app/models/coupon.py`, `schemas/coupons.py`, `use_cases/coupons.py`, `api/coupons.py`, endpoint interno em `auth/app/api/panel.py`, migrations S5, rotas Kong e topologia em `shared/messaging.py`. Mudanças no working tree, sem commit automático. React/Android e aprovação final de produto permanecem fora desta evidência de backend.
