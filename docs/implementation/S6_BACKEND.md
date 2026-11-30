# S6 — Notificações, analytics e verificação do núcleo

Implementação incremental sobre S5, em 2026-11-29. As funcionalidades de backend da S6 estão implementadas; **M2 não está homologado**. O usuário aprovou FCM e a política D07, informando que ainda não há projeto Firebase nem dispositivo de teste. Testes com provedor simulado não comprovam envio real. React/Android, Leaflet e confirmação em aparelho permanecem em P4.

## Contratos de notificações — S6.1/S6.2

Todos os endpoints públicos usam `/api/v1`, JWT RS256 e RBAC pelo Kong e pelo serviço.

| Endpoint | Permissão e comportamento |
| --- | --- |
| `PUT /me/interests` | Turista; Auth continua sendo a autoridade das categorias. A transação publica `tourist.profile.changed` com versão monotônica. |
| `GET /subscriptions` | Turista; consulta a projeção local dos seus interesses. `PUT /subscriptions` agora retorna `410 interests_owned_by_auth`, orientando usar Auth. |
| `GET/PUT /notification-preferences` | Turista; corpo de escrita `{"enabled":false}` cancela entregas pendentes. Reativar não reenvia conteúdo cancelado. |
| `POST /devices` | Turista; corpo `{"token":"TOKEN_FCM"}` registra/renova dispositivo Android. Tokens são cifrados com chave exclusiva; o hash evita duplicação. A resposta nunca contém token. |
| `GET /devices`, `DELETE /devices/{id}` | Somente dispositivos próprios. Remoção desativa e apaga o token cifrado. Dispositivo ativo vinculado a outra conta recebe `409`; é preciso removê-lo da conta anterior. |
| `GET /notifications`, `PATCH /notifications/{id}/read` | Inbox própria e leitura idempotente; ID de outro usuário recebe `404`. |
| `GET /admin/push/status` | Administrador; provedor configurado e quantidades por estado de entrega. |
| `GET /admin/push/dead-letters` | Administrador; fila de falhas persistida, paginada por limite, sem tokens. |
| `POST /admin/push/dead-letters/{id}/retry` | Administrador; reinicia tentativas de uma entrega morta e grava auditoria append-only. Elegibilidade é reavaliada antes do envio. |

Novos pontos, eventos e rotas ativas publicam uma intenção com todas as categorias. Conclusão de rota preserva a notificação transacional anterior, agora com tipo `route_completed`, distinto de `new_route`. O consumidor deduplica por usuário/tipo/origem; a entrega por dispositivo tem sua própria constraint de unicidade. Inbox e intenções de push são gravadas na transação do consumidor/inbox RabbitMQ.

Para evitar corrida entre filas de conteúdo e interesses, a seleção dos destinatários consulta o contrato interno paginado do Auth. O worker também consulta o perfil vigente antes de enviar. Falhas de rede não autorizam envio com preferências presumidas. Opt-out, remoção do dispositivo, perda de interesse e inatividade são reavaliados. A ordem de bloqueios preserva as atualizações de preferências e o processamento concorrente.

**D07 aprovada:** FCM HTTP v1; credencial por arquivo secreto; tokens expiram após 90 dias sem renovação; token `UNREGISTERED` é desativado e esquecido; até cinco tentativas com backoff de 60, 120, 240 e 480 segundos, respeitando `Retry-After` maior. Falhas permanentes e tentativas esgotadas ficam em `notifications.push_deliveries` com estado `dead`, a DLQ de aplicação. A DLQ de mensagens RabbitMQ continua separada, conforme a infraestrutura S2.

O adaptador usa OAuth2 de conta de serviço, TLS e timeouts. Mensagens Android são **data messages** com `notification_id`, tipo, origem, título e corpo. O cliente precisa exibir a mensagem e deduplicar pelo ID. Um crash após o FCM aceitar e antes do commit pode repetir o envio; não há promessa de exactly-once. `sent` significa aceitação pelo provedor, não recebimento no aparelho.

Configuração padrão: `PUSH_PROVIDER=disabled`. O worker preserva as intenções e não simula sucesso. Para habilitar FCM, configure `FCM_CREDENTIALS_PATH` e use `compose.fcm.yaml`; nunca coloque a credencial no repositório ou no chat. Referências: [FCM HTTP v1](https://firebase.google.com/docs/cloud-messaging/send/v1-api), [erros e Retry-After](https://firebase.google.com/docs/cloud-messaging/error-codes), [gestão de tokens](https://firebase.google.com/docs/cloud-messaging/manage-tokens). O prazo de 90 dias é política do PassaNorte, não prazo anunciado pelo provedor.

## Analytics — S6.3/S6.4

| Endpoint administrativo | Resultado |
| --- | --- |
| `GET /dashboard/summary` | Turistas cadastrados, logins de turistas, visitas validadas, guaranás emitidos e gastos; uma consulta SQL e um snapshot MVCC. |
| `GET /accesses` | Conta exclusivamente logins de turistas. Login do painel, refresh e leitura de catálogo não contam. |
| `GET /rankings/tourist-spots` | Visitas por ponto, em ordem decrescente, desempate pelo ID estável. Mantém `segment=day/month/year` para compatibilidade. |
| `GET /heatmap` | Pontos com visitas no período, coordenadas do ponto e intensidade proporcional. Retorna identificação/atribuição OpenStreetMap para integração Leaflet em P4; sem API paga. |
| `GET /distributions/country-of-origin` | Turistas distintos com visita no período; país soma 100% quando há população. |
| `GET /distributions/interests` | Mesmo denominador de turistas distintos; múltipla seleção pode somar mais de 100%, indicado por `multiple_selection`. |

Todos aceitam `period=day|week|month|year|custom|all` (padrão `month`). Custom exige `from` e `to` ISO, com limite inicial inclusivo e final exclusivo. Datas sem offset usam `DEPLOYMENT_TIMEZONE` (America/Manaus); intervalos invertidos ou inválidos retornam 422. Os períodos correntes terminam no instante da consulta. Distribuições usam o perfil vigente projetado; não são uma reconstrução histórica dos interesses.

Eventos: `tourist.profile.changed`, `tourist.login`, `visit.validated`, `guarana.credited`, `guarana.debited`, `coupon.redeemed` e `coupon.validated`. São deduplicados pela inbox e por identidade de negócio, mantendo os instantes originais. Crédito só publica evento ao inserir um novo lançamento. Coordenadas do heatmap são do ponto; GPS do turista não é persistido. Campos de identidade recebidos pelo contrato interno não incluem nome, e-mail, documento ou telefone.

Auth agora persiste `tourist_accesses`, com INSERT/SELECT para runtime, na transação da sessão e outbox. Isso permite conciliar e reemitir logins novos por ID/instante. Os logins anteriores à S6 permanecem na projeção existente: não são inventados novos registros de origem para um histórico que o Auth anterior não persistia. `access_logs` e a antiga fila `access.registered` são legados e não alimentam indicadores atuais.

## Operação, migrations e recuperação — S6.5/S6.6

Migrations próprias adicionam versão dos interesses e fonte de logins no Auth, dimensões/fatos em Insights, preferências, dispositivos, entregas e auditoria em Notificações. Os dados anteriores são preservados. Runtime não ganha joins ou permissões entre schemas. A consulta SQL operacional de conciliação é executada pelo operador, não pelos serviços.

Em uma instalação S5 existente, gere somente a nova chave:

```powershell
uv run --frozen python scripts/generate_secrets.py --add-s6
docker compose --env-file .env.example up --build -d --wait --wait-timeout 180
docker compose --env-file .env.example up -d --no-deps --force-recreate --wait kong
```

O segundo comando de atualização do Kong recarrega as rotas e elimina endereços upstream antigos após recriar containers. Instalação limpa usa a preparação de segredos e o único comando `uv run --frozen python scripts/bootstrap.py` documentado no README; chatbot não é necessário.

Execute uma vez após o upgrade, e novamente se precisar reconciliar projeções. Cada processo usa apenas o banco do seu domínio; dados de outro domínio são consultados por contrato HTTP:

```powershell
foreach ($domain in @('auth','benefits','gamification','insights')) {
  Get-Content -Raw scripts/backfill_s6.py | docker compose --env-file .env.example exec -T $domain python - $domain
  if ($LASTEXITCODE -ne 0) { throw "Falha no backfill de $domain" }
}
Get-Content -Raw scripts/reconcile_s6.sql | docker compose --env-file .env.example exec -T db psql -X -v ON_ERROR_STOP=1 -U passanorte -d passanorte
```

Aguarde outbox/filas esvaziarem antes da conciliação. Backfill preserva IDs e instantes; a recuperação de coordenadas ausentes usa o cadastro atual do ponto, sem substituir coordenadas históricas existentes. Ausência da fonte deve ser investigada; o script não fabrica dimensões. Fonte de cadastro usa o instante de consentimento quando disponível; cadastros legados sem instante conhecido não recebem data fictícia.

Para habilitar envio real depois de fornecer a credencial:

```powershell
$env:FCM_CREDENTIALS_PATH = 'C:/caminho-protegido/firebase-service-account.json'
docker compose --env-file .env.example -f compose.yaml -f compose.fcm.yaml up -d --build --wait notifications
```

Não habilite FCM com tokens sintéticos de testes. Registre um token válido e confirme `provider_message_id` antes de validar a recepção Android. A chave `notification-token.key` precisa acompanhar o backup; sua perda impede recuperar tokens cifrados. Para rollback das migrations econômicas/projeções, interrompa escritas e restaure backup consistente com a versão correspondente das aplicações. Não apague tabelas de entrega ou fatos para “zerar” falhas.

As verificações RS256 continuam por requisição. Para reduzir leituras concorrentes de arquivos montados, as chaves públicas têm cache de até **1 segundo**, com recarga protegida por lock; falha de recarga não usa chave vencida. Issuer/audience vêm da configuração de processo validada na inicialização. Testes cobrem rotação e falha fechada.

## Evidências e limites do aceite M2

| Área | Evidência |
| --- | --- |
| Notificações | Jornada Kong cria ponto/rota/evento: só interessado habilitado recebe inbox; outro turista com opt-out não recebe. Queda e reinício reais do RabbitMQ preservam intenções. |
| Push | Contratos FCM simulam sucesso, 429/503, token inválido e erro permanente. PostgreSQL: 20 workers disputam uma entrega, um processamento; crash após aceitação simulada repete o mesmo ID para deduplicação no cliente. **Envio real pendente.** |
| Analytics | Totais conciliados com fontes; replay de fontes com IDs estáveis; testes de período, visitantes distintos, múltiplos interesses e desempate. |
| Migrations | Ensaio `verify_s2_migration.sh --s6` em banco isolado, preservando legado S2–S5 e verificando privilégios e unicidade. |
| Backup/restore | Dump restaurado em database isolado, comparação de dados/ownership/grants e verificações negativas de privilégios. |
| Segurança | RBAC/ownership, segredos externos, auditoria imutável, scan Gitleaks sem achados. |
| Carga | Relatórios JSON `S6_LOAD*` preservam os ensaios e suas limitações; ver avaliação de desempenho abaixo. |

Reprodução:

```powershell
uv run --frozen ruff check src tests scripts
uv run --frozen mypy src
uv run --frozen pytest -q
uv run --frozen python scripts/smoke_s6.py --exercise-outage
Get-Content -Raw scripts/verify_s6_push.py | docker compose --env-file .env.example exec -T notifications python -
uv run --frozen python scripts/smoke_s6.py --load --report docs/implementation/S6_LOAD_FINAL.json
& 'C:/Program Files/Git/bin/bash.exe' scripts/verify_s2_migration.sh --s6
& 'C:/Program Files/Git/bin/bash.exe' scripts/verify_s2_restore.sh .env.example
uv run --frozen python scripts/check_secrets.py
```

Execute carga sem recriar serviços ou rodar outros ensaios simultaneamente. São 50 clientes virtuais concorrentes com **uma identidade administrativa**, dataset sintético pequeno e HTTPS/Kong local; não são 50 pessoas nem evidência de escala em produção. Ambiente: Windows/Docker Desktop, Intel i5-12450HX, VM Docker com 12 CPUs e ~7,62 GiB; cada serviço tem limite de 1 CPU/512 MiB, PostgreSQL 768 MiB. O gerador mede conexão nova e reutilizada separadamente, respeitando o rate limit.

### Resultado final da validação

Regressão final: **165 testes passaram**, um aviso de depreciação Starlette/httpx. Ruff aprovado; mypy aprovado em 139 arquivos. Jornada HTTPS/Kong, disputa entre 20 workers, migração de legado e backup/restore passaram. Replay das fontes executado duas vezes; após convergência das filas, reconciliação aprovada: 66 turistas, 63 visitas, 67 guaranás creditados e 12 gastos. Dois logins da nova fonte Auth conferem em ID/usuário/instante; 64 logins anteriores permanecem históricos na projeção.

[S6_LOAD_FINAL.json](S6_LOAD_FINAL.json): 50/50 respostas bem-sucedidas em cada rodada; conexões novas p95 922,70 ms, reutilizadas p50 711,74 ms e **p95 1.177,17 ms**; upstream informado pelo Kong p95 16 ms. **S6.AC3 não atendido neste ambiente**. A diferença indica investigar gateway/transporte/gerador; o cabeçalho upstream não substitui a medida ponta a ponta nem comprova sozinho a causa. Próxima validação deve medir também de dentro da rede Docker e em ambiente de homologação, mantendo o limite original.

Os relatórios INITIAL, LOAD e ASYNC preservam medições anteriores acima da meta. KEEPALIVE teve 502 durante recriação de serviços e é inválido para avaliação de desempenho; não foi utilizado como aceite. O ensaio FINAL foi isolado de builds e outros testes.

### Rastreabilidade do núcleo

| Requisitos | Situação de backend / limite |
| --- | --- |
| RF01–RF11, RF16–RF19, RF22–RF34, RF36–RF38 | Base S1–S5 preservada pela regressão; jornada integrada de check-in/crédito/resgate/uso exercitada. RF20/RF21/RF35 e demais itens pós-MVP não foram promovidos. |
| RF12–RF15 | Indicadores, ranking, heatmap e distribuições implementados. Leaflet e gráficos em clientes permanecem em P4. |
| RF17/RF18 | Login exclusivamente turístico, fonte persistente e sincronização versionada de interesses. |
| RF39 | Pipeline e adaptador implementados; aceite externo FCM/aparelho pendente por ausência de projeto/credenciais/dispositivo informada pelo usuário. |
| RNF03/RNF04/RNF12/RNF13, RN24/RN25 | Contratos, códigos de erro, datas/fuso e coordenadas suportam os clientes; UI, acessibilidade, idioma e mapas não estão homologados neste backend. |
| RNF08/RNF10/RNF16/RNF17 | Constraints, concorrência, retry, Compose, backup/restore, auditoria e testes com evidência local. |
| RNF09 | Desempenho medido no ambiente acima; meta e limites registrados, sem extrapolação para produção. |
| RNF14/RNF15, RN20/RN26 | Cidade/fuso parametrizados, categorias compartilhadas via contrato, OSM sem API paga; nenhum custo futuro do provedor é garantido. |

S7/S8 não foram iniciadas. M2 continua pendente da meta de desempenho, envio real, confirmação dos clientes em P4 e homologação formal de produto. Alterações no working tree, sem commit automático.
