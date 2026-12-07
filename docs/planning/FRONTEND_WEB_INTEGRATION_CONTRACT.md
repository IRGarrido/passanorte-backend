# PassaNorte — plano e contrato de integração Web

**Data:** 03/12/2026. **Contrato documental:** 1.0. **API:** `/api/v1`.

**Referência de código:** commit `bda938356ec300326838bb1eb19612fb7606e8f2`, pacote `0.1.0`, núcleo S1–S6. Este documento descreve a implementação presente no repositório, não apenas os requisitos planejados. Sua elaboração foi feita por inspeção de código, configuração e testes existentes; não constitui homologação de uma instalação em execução.

## 1. Objetivo, escopo e autoridade do contrato

Orientar a construção da aplicação Web, prioritariamente o **painel administrativo e a área de validação do fornecedor**, com contratos HTTP, responsabilidades cliente/servidor, navegação, tratamento de falhas e plano de entrega. A jornada turística é incluída como contrato complementar compartilhado com os demais clientes; não é pré-requisito para entregar o painel.

Convenções de leitura:

- **Implementado:** comportamento constatado no código desta revisão.
- **Estratégia Web:** decisão proposta para o frontend a construir; não significa que já exista uma aplicação Web neste repositório.
- **Evolução:** capacidade que exige trabalho adicional e não deve ser apresentada como disponível.

Em caso de divergência, conferir handlers, schemas e gateway da mesma revisão. Os OpenAPI auxiliam a tipagem, mas diversas respostas são `dict` sem schema detalhado; seus campos e regras estão explicitados aqui. Documentos históricos, inclusive `docs/rotas.json`, não substituem essa conferência.

## 2. Estratégia cliente–servidor

```mermaid
flowchart LR
    Web[Web: painel admin / fornecedor] -->|HTTPS JSON + Bearer| Kong[Kong: API pública única]
    Kong --> Auth[Auth: identidade e sessão]
    Kong --> Catalog[Catalog: pontos, eventos e rotas]
    Kong --> Benefits[Benefits: parceiros e cupons]
    Kong --> Insights[Insights: indicadores]
    Kong --> Notifications[Notifications: operação de push]
    Kong --> Gamification[Gamification: jornada turística]
    Catalog --> Events[Eventos persistentes / RabbitMQ]
    Benefits --> Events
    Auth --> Events
    Gamification --> Events
    Events --> Insights
    Events --> Notifications
```

### 2.1 Divisão de responsabilidades

| Responsabilidade | Cliente Web | Backend |
| --- | --- | --- |
| Identidade | Formulário, estado da sessão, renovação coordenada, encerramento | Credenciais, emissão/rotação de tokens, papéis, vínculo com parceiro |
| Autorização | Guardas de navegação e ações coerentes com o papel | Decisão obrigatória de permissão em cada endpoint |
| Dados | Formulários, apresentação, filtros locais e cache temporário | Fonte de verdade, validação final, persistência e regras de negócio |
| Integridade | Bloquear submissão dupla e conservar intenção durante falha | Transações, constraints, estoque, saldo, idempotência e auditoria |
| Indicadores | Selecionar período e renderizar valores recebidos | Projetar eventos e calcular agregações |
| Notificações | Exibir estado do provedor e solicitar reprocessamento | Selecionar destinatários, enviar, deduplicar e aplicar opt-out |

**Estratégia Web inicial:** aplicação cliente consumindo diretamente Kong. Usar módulos `auth`, `catalog`, `partners`, `coupons`, `analytics` e `push`, todos sobre um único cliente HTTP. A organização não pressupõe uma biblioteca específica: o essencial é centralizar sessão, parsing, erros, cancelamento e política de tentativas. Não duplicar regras econômicas no navegador.

Separar estado remoto (entidades, listas, indicadores) de estado de interface (modal, ordenação, rascunho). Armazenar filtros de tela na URL quando útil para navegação compartilhável. Nunca colocar tokens, códigos de resgate ou dados pessoais sensíveis na URL.

O navegador não acessa bancos, RabbitMQ, portas dos serviços ou `/internal/*`. Não existem WebSocket/SSE neste contrato: atualizações ocorrem por consultas explícitas e revalidação controlada.

### 2.2 Conectividade e ambientes

| Item | Contrato atual / preparação |
| --- | --- |
| Base local | `https://localhost:8443/api/v1` |
| Produção/homologação | URL pública configurada por ambiente; hospedagem ainda não entregue neste repositório |
| Serviços internos | Não usar `8001`, `8002`, `8004`, `8005`, `8006` ou `8008` no cliente |
| CORS | `EDGE_CORS_ORIGIN` aceita origens exatas separadas por vírgula, sem espaços; padrão local é `http://localhost:3000,https://localhost:8443` |
| Exemplo de desenvolvimento | Se a Web estiver em `http://localhost:5173`, configurar essa origem no Kong e reaplicar sua configuração |
| Credenciais cross-origin | Kong usa `credentials: false`; a API autentica por Bearer, não por cookies |
| Cabeçalhos aceitos por CORS | `Authorization`, `Content-Type`, `X-Request-Id`, `Idempotency-Key` |
| Cabeçalho exposto | `X-Request-Id` |
| Rate limit atual | 100 requisições/minuto por IP, política local do Kong; várias abas e usuários atrás do mesmo IP compartilham o limite |
| Timeouts do gateway | Conexão: 5 s; leitura/escrita: 30 s; zero retries automáticos no upstream |
| OpenAPI em desenvolvimento | `/openapi/{serviço}.json`; Swagger: `/docs/{serviço}`; nomes: `auth`, `catalog`, `gamification`, `benefits`, `insights`, `notifications` |

Confiar no certificado HTTPS local antes de testar o navegador. Uma falha de certificado ou CORS deve ser distinguida de uma rejeição de credenciais. Somente URL pública, cidade/fuso de apresentação e opções públicas podem compor a configuração distribuída à Web; nenhuma chave JWT, credencial Firebase ou senha de serviço.

## 3. Sessão e autorização

### 3.1 Papéis e áreas

| Funcionalidade | `admin` | `supplier` | `tourist` |
| --- | --- | --- | --- |
| Entrar com `panel: true` | Sim | Sim, se conta e parceiro ativos | Não: 403 |
| Consultar/editar o próprio perfil | Sim | Sim | Sim |
| Gerenciar usuários do painel | Sim | Não | Não |
| Gerenciar catálogo, parceiros e cupons | Sim | Não | Não |
| Consultar indicadores e operação de push | Sim | Não | Não |
| Validar código resgatado | Sim, inclusive de parceiro inativo | Somente do próprio parceiro ativo | Não |
| Resgatar cupom, saldo, visitas, inscrições, inbox | Não | Não | Sim |
| Ler catálogo público | Sim | Sim | Sim; também anônimo |

O fornecedor não possui uma API própria de gestão de ofertas nem de histórico de validações. Seu painel inicial contém **validar cupom e perfil**. Não mostrar dashboard administrativo ou tentar carregar `/partners` para esse papel. O `partner_id` do perfil é a referência de vínculo disponível para a Web.

### 3.2 Contratos de sessão

Todos os caminhos das tabelas HTTP são relativos a `/api/v1`. `—` significa ausência de corpo, não JSON vazio obrigatório. Sucesso sem código explícito é 200.

| Método / caminho | Autorização | Entrada | Sucesso |
| --- | --- | --- | --- |
| `POST /session` | Pública | `{email, password, panel: true}` no painel | `TokenResponse` |
| `POST /session/refresh` | Refresh no corpo | `{refresh_token}` | Novo `TokenResponse` |
| `DELETE /session` | Refresh no corpo; dispensa access válido | `{refresh_token}` | 204 sem corpo |
| `GET /me` | Qualquer papel autenticado, conta ativa | — | `Me` |
| `PATCH /me` | Mesmo requisito | Campos opcionais `name`, `surname`, `phone` | `Me` |

```typescript
type TokenResponse = {
  access_token: string;
  refresh_token: string;
  expires_in: number; // segundos
  token_type: "bearer";
};
type Me = {
  id: string;
  role: "admin" | "supplier" | "tourist";
  name: string;
  surname: string;
  email: string;
  country_of_origin: string;
  partner_id: string | null;
};
```

`GET /me` não devolve telefone, documentos nem `is_active`. A tela de perfil pode enviar um novo telefone, mas não deve pressupor que conseguirá carregar o atual. Alteração de e-mail/senha pelo próprio perfil não faz parte desse endpoint.

### 3.3 Fluxo obrigatório da Web

1. Enviar login com `panel: true`; após sucesso, guardar o par de tokens e consultar `/me` antes de montar menus.
2. Redirecionar `admin` para `/admin/dashboard` e `supplier` para `/fornecedor/validar-cupom`. Rejeitar entrada do turista no painel mesmo que obtenha token por outra jornada.
3. Enviar `Authorization: Bearer <access_token>` somente para a origem da API configurada. Não anexar o refresh às chamadas de domínio.
4. Renovar próximo do vencimento usando `expires_in` ou, uma única vez, após 401 em chamada protegida. Compartilhar **uma única renovação em andamento** entre requisições da sessão.
5. Substituir access e refresh juntos. O refresh anterior é de uso único: reutilizá-lo revoga a família. Não fazer retry automático do refresh, inclusive após timeout com resultado desconhecido; nessa situação, solicitar novo login.
6. Se o refresh falhar, limpar sessão/cache e voltar ao login. Não interceptar o próprio login/refresh em um ciclo de renovação. Em 403, apresentar acesso negado sem renovar.
7. No logout, tentar `DELETE /session` com o refresh atual e limpar estado local mesmo se a rede falhar. Se o servidor não confirmar, a revogação remota não está garantida.

**Armazenamento proposto nesta entrega:** tokens somente em memória, sem persistência em `localStorage`, `sessionStorage`, IndexedDB ou caches do service worker. Recarregar a página exige login; cada aba inicia sua sessão independente. Esse compromisso evita introduzir um backend adicional apenas para integrar a versão atual. Rascunhos com senhas nunca devem ser persistidos.

**Evolução para sessão persistente:** BFF na mesma origem, com tokens exclusivamente no servidor e cookie de sessão `HttpOnly`, `Secure`, política `SameSite` e proteção CSRF apropriadas. O BFF não existe hoje e exigiria contrato próprio, armazenamento de sessão e coordenação de refresh por sessão. Não simular cookies HttpOnly via JavaScript ou assumir que Kong já autentica por cookie.

Access tokens duram 15 minutos e refresh 7 dias por padrão, ambos configuráveis. Logout revoga a família de refresh, mas não há revogação global imediata de access JWT em todos os serviços. Grande parte do RBAC valida assinatura/papel sem consultar a atividade da conta; `/me` consulta a conta e a validação de cupom reconsulta o validador. Desativar usuário não deve ser anunciado como bloqueio instantâneo de todo access ainda válido. Revalidação global imediata é uma evolução de backend.

## 4. Mapa de rotas da aplicação Web

Estas são **URLs propostas de navegação**, não endpoints existentes do backend. O host da Web deve servir a aplicação também ao acessar diretamente uma URL interna.

| URL Web | Papel | Dados/ações HTTP principais |
| --- | --- | --- |
| `/login` | Anônimo | `POST /session`, `GET /me` |
| `/perfil` | Admin/fornecedor | `GET/PATCH /me` |
| `/admin/dashboard` | Admin | Seis consultas de Insights; categorias e pontos para rótulos |
| `/admin/pontos` | Admin | `GET /admin/tourist-spots` |
| `/admin/pontos/novo` | Admin | `GET /categories`, `POST /tourist-spots` |
| `/admin/pontos/:id` | Admin | `GET /admin/tourist-spots/{id}`, edição, horários, status e remoção |
| `/admin/eventos` e `/admin/eventos/novo` | Admin | `GET /admin/events`, pontos, `POST /events` |
| `/admin/eventos/:id` | Admin | Localizar na lista administrativa; `PATCH/DELETE /events/{id}` |
| `/admin/rotas` e `/admin/rotas/nova` | Admin | `GET /admin/routes`, pontos, categorias, `POST /routes` |
| `/admin/rotas/:id` | Admin | Localizar na lista administrativa; `PATCH/DELETE /routes/{id}` |
| `/admin/parceiros` e `/admin/parceiros/novo` | Admin | `GET/POST /partners` |
| `/admin/parceiros/:id` | Admin | `GET/PATCH/DELETE /partners/{id}` |
| `/admin/usuarios` e `/admin/usuarios/novo` | Admin | `GET/POST /panel/users`; parceiros ativos para fornecedor |
| `/admin/usuarios/:id` | Admin | Localizar na lista; `PATCH/DELETE /panel/users/{id}` |
| `/admin/cupons` e `/admin/cupons/novo` | Admin | `GET /admin/coupons`, parceiros, `POST /coupons` |
| `/admin/cupons/:id` | Admin | `GET/PATCH/DELETE /coupons/{id}` |
| `/admin/validar-cupom` | Admin | `POST /coupon-validations` |
| `/fornecedor/validar-cupom` | Fornecedor | Mesmo endpoint, escopo decidido no servidor |
| `/admin/notificacoes/push` | Admin | Status, dead letters e retry |
| `/acesso-negado` | Qualquer | Estado local; sem chamada obrigatória |

Em acesso direto a uma tela sem endpoint de detalhe administrativo, buscar a lista correspondente e localizar pelo ID. Não depender de estado passado pela navegação anterior. Mostrar “não encontrado” se ausente e não substituir por leitura pública que oculta registros inativos. Filtros/busca/paginação dessas listas são locais nesta versão; não enviar `page`, `limit` ou `sort` sem suporte real.

## 5. Convenções de dados e erros

- JSON em `snake_case`; IDs são strings opacas. Não presumir sequência, tipo numérico ou reutilizar IDs de exemplos.
- Enviar `Content-Type: application/json` quando houver JSON. Em 204, não tentar executar `response.json()`.
- Não há envelope universal: muitas listas são `{items}`, algumas incluem `total`; objetos individuais são retornados diretamente.
- PATCH é parcial. Omissão e `null` não são equivalentes: vários handlers descartam `null`. As exceções explicitadas abaixo devem ter testes próprios.
- Datas de eventos e períodos: enviar ISO 8601 com offset, preferencialmente UTC. A cidade/fuso do produto vem da implantação, padrão `Manaus`/`America/Manaus`, não do fuso do computador do operador.
- Não interpretar todo timestamp sem offset como hora local do navegador. Visitas e inbox usam serialização legada com `str(datetime)`; normalizar timestamps sem offset dessas fontes como UTC, conforme a origem de gravação, até padronização do backend.
- Guaranás, custo, estoque e recompensa são inteiros; preço de ingresso é número monetário não negativo. Mostrar guaranás separadamente de moeda e evitar arredondar valores econômicos para decidir transações.
- O servidor não oferece ETag/`If-Match` ou versão de edição nas entidades administrativas. Não prometer detecção de edição concorrente: atualizar dados ao entrar no formulário, enviar apenas campos alterados e reconsultar após salvar.

Erro de aplicação usual:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Payload inválido.",
    "details": {"fields": [{"loc": ["body", "name"], "type": "string_too_short"}]}
  }
}
```

| Situação | Comportamento da Web |
| --- | --- |
| 400/422 | Preservar formulário; associar `details.fields[].loc` ao campo; exibir regra de domínio quando houver |
| 401 | Renovação única nas condições da seção 3; credenciais inválidas permanecem no formulário de login |
| 403 | Acesso negado ou vínculo inválido; nenhuma tentativa de contornar o papel |
| 404 | Registro removido/indisponível; oferecer retorno à lista e atualizar cache |
| 409 | Mostrar conflito específico; recarregar entidade/estoque quando aplicável |
| 410 | Recurso descontinuado; usar `/me/interests` em lugar de escrita em `/subscriptions` |
| 429 | Pausar novas tentativas, informar limite e aplicar espera; respeitar `Retry-After` se acessível |
| 5xx, timeout, offline | Falha transitória ou resultado desconhecido; preservar dados e disponibilizar recuperação apropriada |

Kong pode responder com outro formato ou texto, inclusive em 401/429/502; o parser deve aceitar resposta sem `error`. `Retry-After` não está entre os headers expostos por CORS atualmente, portanto usar espera local quando inacessível. Capturar `X-Request-Id` para suporte, sem gravar tokens, senhas, CPF, telefone ou códigos de cupom nos logs.

Exceção implementada: check-in fora do raio retorna 422 com `{status: "rejected", distance_m, tolerance_m}`, sem envelope `error`. Preservar essa informação no adaptador de visitas.

## 6. Contratos administrativos de identidade e parceiros

### 6.1 Usuários do painel — Auth

Todas as operações abaixo exigem `admin`.

| Método / caminho | Entrada | Saída |
| --- | --- | --- |
| `GET /panel/users` | Sem filtros | `{items: PanelUser[]}` incluindo inativos |
| `POST /panel/users` | `PanelUserCreate` | 201, `PanelUser` |
| `PATCH /panel/users/{user_id}` | `name?`, `surname?`, `email?`, `partner_id?`, `is_active?` | `PanelUser` |
| `DELETE /panel/users/{user_id}` | — | 204; desativa |

`PanelUser = {id, name, surname, email, role, partner_id, is_active}`; `role` é `admin|supplier`, `partner_id` é string ou `null` e `is_active` é booleano.

Criação exige `name` e `surname` de 1–120 caracteres, `email` válido, `password` com mínimo de 8 caracteres no schema e 8–72 bytes UTF-8 na regra compartilhada, `role` e opcionalmente `partner_id`. Fornecedor exige parceiro ativo existente; administrador deve ter `partner_id: null` ou omitir o campo. E-mail é normalizado para comparação/cadastro.

Não existem `GET /panel/users/{id}`, edição de `role`, alteração de senha por PATCH ou listagem administrativa de turistas. `partner_id: null` no PATCH é descartado; não representa desvinculação. Desativar a própria conta administrativa retorna `409 self_deactivation`. Conflitos de identidade retornam `409 duplicate_identity`; vínculo inválido retorna `422 invalid_partner`. Desativação/troca de parceiro revoga os refresh tokens do usuário.

### 6.2 Parceiros — Benefits

Todas as operações exigem `admin`.

| Método / caminho | Entrada | Saída |
| --- | --- | --- |
| `GET /partners` | Sem filtros | `{items: Partner[]}` incluindo inativos |
| `GET /partners/{partner_id}` | — | `Partner` |
| `POST /partners` | `{name, cnpj, contact}` | 201, `Partner` |
| `PATCH /partners/{partner_id}` | Campos da criação opcionais e `is_active?` | `Partner` |
| `DELETE /partners/{partner_id}` | — | 204; desativa |

`Partner = {id, name, cnpj, contact, is_active}`. Nome e contato: 1–255 caracteres; CNPJ é validado/normalizado no servidor. Duplicidade: `409 duplicate_identity`. Reativação é `PATCH {is_active: true}`. O `DELETE` não apaga histórico.

Ordem da jornada: criar parceiro → criar usuário fornecedor vinculado → criar cupom. Desativar parceiro afeta login/refresh do fornecedor, disponibilidade de resgate e validação pelo fornecedor. Cupons emitidos preservam snapshot; administrador pode validar resgate já emitido mesmo com parceiro inativo.

## 7. Contratos de catálogo

### 7.1 Categorias e pontos

| Método / caminho | Papel | Entrada | Saída |
| --- | --- | --- | --- |
| `GET /categories` | Público | — | `{items: [{id, name}]}`; somente ativas |
| `GET /tourist-spots` | Público | `category?`, `status?`, `lat?`, `lng?`, `q?`, `interests?` | `{items: Spot[], total}` |
| `GET /tourist-spots/{spot_id}` | Público | — | `SpotDetail`, sem fechados permanentemente/removidos |
| `GET /tourist-spots/{spot_id}/external-links` | Público | — | `{links: Record<string,string>}` |
| `GET /admin/tourist-spots` | Admin | Sem filtros | `{items: SpotDetail[]}`; inclui fechados permanentemente, exclui removidos |
| `GET /admin/tourist-spots/{spot_id}` | Admin | — | `SpotDetail` |
| `POST /tourist-spots` | Admin | `SpotCreate` | 201, `{id, name, status}` |
| `PATCH /tourist-spots/{spot_id}` | Admin | Campos de criação opcionais | `{id, name, status}` |
| `PUT /tourist-spots/{spot_id}/schedule` | Admin | `{schedule: ScheduleWindow[]}` | `{id, schedule}` |
| `PATCH /tourist-spots/{spot_id}/status` | Admin | `{status}` | `{id, status}` |
| `DELETE /tourist-spots/{spot_id}` | Admin | — | 204; remoção lógica |

`Spot` contém `id`, `name`, `description`, `latitude`, `longitude`, `status`, `address`, `image_url`, `duration_minutes`, `maps_url`, `categories: [{id,name}]`. Endereço, imagem e duração podem ser nulos na leitura. `SpotDetail` acrescenta `tolerance_radius_m`, `schedule`, `events` e `timezone`.

`SpotCreate`:

| Campo | Tipo / validação |
| --- | --- |
| `name` | String obrigatória, 1–255 |
| `description` | String obrigatória, 1–2000 |
| `latitude`, `longitude` | Números obrigatórios; −90…90 e −180…180 |
| `address` | String obrigatória, 1–500 |
| `category_ids` | 1–100 IDs; categorias ativas existentes |
| `image_url` | URL HTTP(S) opcional; não há upload |
| `duration_minutes` | Inteiro positivo opcional |
| `tolerance_radius_m` | Inteiro ≥1 opcional; ausência utiliza configuração do backend |

Criação começa em `open`. Status possíveis: `open`, `temporarily_closed`, `permanently_closed`. O último é terminal: tentativa de mudar seu status retorna `409 invalid_status_transition`. Fechamento permanente/remoção retira o ponto das rotas e publica alteração para reconciliação de progresso. Reabrir ponto temporariamente fechado é permitido.

Horários usam **0=domingo, …, 6=sábado**, independentemente da numeração da biblioteca de datas da Web. Cada janela tem `day_of_week`, `opens_at`, `closes_at` e `all_day` opcional (padrão false). Horas são strings `HH:MM`; fechamento aceita `24:00`. `all_day: true` normaliza para `00:00–24:00`. Janelas precisam ser crescentes no mesmo dia e não sobrepostas (`422 schedule_overlap`); fracionar uma janela que cruza meia-noite em dois dias. Até 168 janelas. PUT substitui a agenda inteira; lista vazia remove as janelas. Ausência de agenda não deve ser interpretada pelo frontend como garantia de abertura/validação de visita.

Criação/edição do ponto e agenda são requisições separadas: se o ponto salvar e a agenda falhar, manter o ID e informar sucesso parcial, permitindo reenviar somente a agenda. Não recriar o ponto. Após PATCH, reconsultar o detalhe porque a resposta não contém a entidade completa. Campos nulos não limpam automaticamente imagem/duração no handler atual.

Na consulta pública, `q` busca nome (até 255 caracteres), `category` é um único ID, `lat`/`lng` devem ser enviados juntos e `interests` é CSV de IDs. A ordenação por relevância/proximidade só é calculada quando há interesses e coordenadas; coordenadas sozinhas não garantem ordenação por distância. No painel, usar listas administrativas e filtros locais.

### 7.2 Eventos

| Método / caminho | Papel | Entrada | Saída |
| --- | --- | --- | --- |
| `GET /events` | Público | `tourist_spot_id?`, `from_date?` ISO | `{items: Event[]}`; eventos vigentes/futuros em pontos disponíveis |
| `GET /admin/events` | Admin | — | `{items: Event[]}`; inclui históricos |
| `POST /events` | Admin | `tourist_spot_id`, `title`, `description`, `starts_at`, `ticket_price`, `ends_at?` | 201, `Event` |
| `PATCH /events/{event_id}` | Admin | Campos opcionais, exceto `tourist_spot_id` | `Event` |
| `DELETE /events/{event_id}` | Admin | — | 204; exclusão |

`Event = {id, tourist_spot_id, title, description, starts_at, occurs_at, ends_at, ticket_price}`. `occurs_at` é alias legado do início; a Web deve escrever `starts_at`. Título 1–255, descrição 1–2000, preço ≥0. `ends_at` é opcional/nulo e deve ser posterior ao início; erro `422 invalid_event_period`. PATCH com `ends_at: null` remove o fim. Não há endpoint de detalhe nem troca de ponto do evento por PATCH.

### 7.3 Rotas turísticas

| Método / caminho | Papel | Entrada | Saída |
| --- | --- | --- | --- |
| `GET /routes` | Público | — | `{items: Route[], total}`; ativas e não removidas |
| `GET /routes/{route_id}` | Público | — | `Route`; inativa retorna 404 |
| `GET /admin/routes` | Admin | — | `{items: Route[]}`; inclui inativas |
| `POST /routes` | Admin | `RouteCreate` | 201, `Route` |
| `PATCH /routes/{route_id}` | Admin | Campos de criação opcionais | `Route` |
| `DELETE /routes/{route_id}` | Admin | — | 204; inativa e remove logicamente |

`RouteCreate = {name, description?, points, category_ids, reward_amount, is_active?}`. Nome 1–255; descrição pode ser nula; `points` é uma **lista ordenada de IDs de pontos**, 2–100 distintos; `category_ids` tem 1–100 IDs distintos e ativos; IDs têm 1–36 caracteres. Recompensa inteira entre 0 e 2147483647; `is_active` padrão true. `Route` devolve esses campos mais `id`, com `description` nula quando ausente.

Pontos removidos ou permanentemente fechados não podem compor a rota (`422 invalid_route_points`). O servidor aceita pontos temporariamente fechados; a UI deve informar o status. PATCH de `points` substitui a lista inteira e preserva a ordem enviada. PATCH com `description: null` limpa a descrição. Não existe `GET /admin/routes/{id}`. Desativação reversível usa PATCH; remoção usa DELETE e não tem restauração pública.

Remover pontos pode reduzir uma rota existente a menos de dois pontos; exibir a composição recebida e exigir correção ao editar/reativar. Alterações de composição podem mudar progresso e gerar conclusão por reconciliação assíncrona. A Web não credita recompensas nem declara conclusão calculando localmente.

## 8. Cupons e validação

### 8.1 Gestão administrativa

| Método / caminho | Papel | Entrada | Saída |
| --- | --- | --- | --- |
| `GET /admin/coupons` | Admin | Sem filtros | `{items: Coupon[]}`; inclui inativos |
| `GET /coupons/{coupon_id}` | Admin/turista | — | `Coupon`; turista não vê cupom/parceiro inativo |
| `POST /coupons` | Admin | `CouponCreate` | 201, `Coupon` |
| `PATCH /coupons/{coupon_id}` | Admin | `title?`, `benefit?`, `conditions?`, `cost?`, `availability?`, `is_active?` | `Coupon` |
| `DELETE /coupons/{coupon_id}` | Admin | — | 204; desativa |

`CouponCreate` exige `partner_id` (1–36), `title` (1–255), `benefit` e `conditions` (1–10000), `cost` e `availability` inteiros estritos entre 1 e 2147483647. Strings são aparadas e campos extras são proibidos. Não enviar `is_active` na criação nem `partner_id` na edição. Parceiro deve estar ativo para criar/reativar (`409 inactive_partner`).

`Coupon = {id, partner_id, partner_name, partner_cnpj, title, benefit, conditions, cost, availability, is_active, already_redeemed, redeemable}`. `availability` é **estoque restante**, não quantidade histórica nem incremento. Um PATCH com 10 define o estoque em 10. Embora a leitura possa retornar zero após esgotamento, o schema de escrita não aceita zero; para retirar oferta, desativá-la. Edição de estoque exige cuidado com resgates simultâneos: não há versão otimista exposta.

`redeemable` considera atividade, estoque e resgate anterior; **não verifica saldo**. Não usá-lo como prova de que o turista pode pagar. Em lista administrativa, `already_redeemed` não representa histórico global dos turistas. Os dados de resgates já emitidos ficam congelados em snapshot mesmo após edição da oferta.

### 8.2 Operação do fornecedor/admin

`POST /coupon-validations`, corpo `{ "code": "CODIGO_LIDO_OU_DIGITADO" }`, permitido a admin/fornecedor. Código de 1–64 caracteres, aparado e normalizado para maiúsculas no servidor. A leitura de QR deve apenas preencher o código; a confirmação do operador envia a transação. Não navegar para uma URL arbitrária contida em QR.

Sucesso 200:

```json
{
  "redemption_id": "id-do-resgate",
  "status": "used",
  "used_at": "2026-12-03T14:00:00Z",
  "validated_by": "id-do-operador"
}
```

| HTTP / código | Significado e apresentação |
| --- | --- |
| 403 `invalid_validator` / `inactive_validator` | Conta ou papel sem vínculo válido; interromper operação |
| 403 `wrong_partner` | Cupom de outro parceiro; fornecedor não pode validá-lo |
| 403 `inactive_partner` | Fornecedor de parceiro inativo; orientar validação administrativa |
| 404 `invalid_code` | Código não encontrado |
| 409 `already_used` | Resgate já utilizado; não tratar como nova validação bem-sucedida |
| 503 | Dependência de autorização indisponível; não presumir confirmação |

Validação é única e não há desfazer, pré-consulta do código ou histórico público de validações do operador. Desabilitar botão enquanto a chamada estiver em andamento. Após timeout, o resultado pode ser desconhecido: não informar sucesso, não repetir automaticamente e não interpretar `already_used` como prova de que a primeira tentativa foi realizada pelo mesmo operador. Uma tela de consulta/recuperação auditável exigirá nova API.

## 9. Indicadores administrativos

Todos os endpoints exigem `admin` e aceitam `period=day|week|month|year|custom|all`, padrão `month`. `day/week/month/year` começam no início do período no fuso da implantação e terminam no instante da consulta; semana começa na segunda-feira. `all` começa em 01/01/1970 no fuso da implantação.

`custom` exige `from` e `to` ISO, com intervalo **[from, to)**: início inclusivo, fim exclusivo. `from >= to`, datas inválidas ou datas enviadas com outro `period` retornam `422 invalid_period`. Para selecionar um dia inteiro, enviar meia-noite inicial e meia-noite do dia seguinte. Usar um construtor de query para codificar offsets com `+` corretamente.

| GET | Corpo de sucesso / significado |
| --- | --- |
| `/dashboard/summary` | `{from, to, registered_tourists, tourist_logins, validated_visits, guarana_credited, guarana_spent}` |
| `/accesses` | `{total, by_period: [{start, end, count, tourist_logins}]}`; **um agregado**, não série temporal diária |
| `/rankings/tourist-spots` | `{items: [{tourist_spot_id, visit_count}]}` em ordem decrescente, desempate por ID |
| `/heatmap` | `{items: [{tourist_spot_id, name, lat, lng, visit_count, weight}], total, map_provider, attribution}` |
| `/distributions/country-of-origin` | `{items: [{country_of_origin, count, share}], total, tourists}` |
| `/distributions/interests` | `{items: [{interest, count, share}], total, tourists, multiple_selection: true}` |

Regras de apresentação:

- Acessos são **logins de turistas**, não pageviews, usuários únicos ou acessos de funcionários. Refresh não gera login turístico.
- `registered_tourists` conta cadastros no período; não é necessariamente a população das distribuições.
- País e interesses usam turistas distintos com visita no período, com perfil vigente projetado. `tourists` é o denominador, `total` é quantidade de grupos. Multiplicar `share` por 100 para exibição percentual; interesses podem somar mais de 100%.
- `interest` identifica categoria: resolver rótulo via `/categories` e conservar fallback para ID desconhecido/inativo.
- Ranking devolve IDs, não nomes: usar mapa de pontos administrativos; para ponto removido sem rótulo atual, manter fallback identificável. Não descartar linha histórica por falha no lookup.
- `heatmap.total` é quantidade de pontos; `weight` é participação das visitas entre os pontos retornados. Coordenadas são dos pontos turísticos, nunca localização individual de turistas. Manter a atribuição OpenStreetMap na interface.
- Ranking ainda aceita `segment=day|month|year`, que **substitui** o período efetivo. A nova Web deve usar somente `period` para manter os widgets coerentes.
- Usar um intervalo `custom` fixo e comum aos widgets quando for necessária comparação com limites idênticos. Chamadas independentes não compartilham um snapshot transacional; mesmo com limites iguais, projeções podem avançar entre respostas.
- Exibir zero real, vazio e indisponível como estados distintos. Uma falha no heatmap não deve esconder cards já carregados. Não inventar curvas diárias a partir de `/accesses`; séries temporais precisam de evolução contratual.

Indicadores são eventualmente consistentes via eventos. Exibir “consultado em” para o instante da consulta, sem chamá-lo de “dados atualizados até”: não há watermark de projeção exposto. Após mudança de origem, permitir atualizar; não fixar SLA de convergência não medido.

## 10. Operação de notificações e push

| Método / caminho | Papel | Entrada | Sucesso |
| --- | --- | --- | --- |
| `GET /admin/push/status` | Admin | — | `{provider, deliveries: Record<string,number>}` |
| `GET /admin/push/dead-letters` | Admin | `limit` inteiro 1–500, padrão 100 | `{items: [{id, notification_id, attempts, last_error}]}` |
| `POST /admin/push/dead-letters/{delivery_id}/retry` | Admin | — | `{id, status: "pending"}` |

`deliveries` só inclui estados presentes; completar estados ausentes com zero apenas para exibição de contadores conhecidos. A fila de falhas é de entregas push da aplicação, não a DLQ genérica do RabbitMQ. Não há cursor/offset nem total paginado nesse endpoint; sinalizar que a lista é limitada.

O retry é auditado, zera tentativas e recoloca em `pending`. Retorna 404 se inexistente e `409 not_dead_letter` se não estiver mais em `dead`. Atualizar status e lista após a ação. “Reprocessamento solicitado” não equivale a “entregue”. `sent` significa aceitação pelo provedor, não leitura/recepção no aparelho.

Provedor padrão é `disabled`. A UI deve informar essa condição e não simular envios. FCM real segue pendente de homologação externa. Não há endpoint para configurar credenciais, alternar provedor, redigir campanhas manuais, enviar broadcast ou consultar auditoria completa. Criação de ponto/evento/rota ativa dispara os fluxos existentes de notificação; a Web não faz chamada adicional de envio. Inbox, dispositivos e preferências pertencem ao turista, não ao operador administrativo.

## 11. Contratos complementares da jornada turística

Esta seção permite compartilhar o cliente HTTP com uma futura área turística Web sem conceder poderes turísticos à conta administrativa. Seus dados são sempre do próprio usuário autenticado.

### 11.1 Cadastro, interesses e descoberta

| Método / caminho | Papel | Entrada / retorno |
| --- | --- | --- |
| `POST /tourists` | Público | Cadastro; 201 com `Me` (seção 3.2), seguido de login separado |
| `GET /me/interests` | Turista | `{category_ids: string[]}` |
| `PUT /me/interests` | Turista | `{category_ids: string[]}` → mesma estrutura validada |
| `GET /subscriptions` | Turista | `{category_ids: string[]}`; projeção assíncrona |
| `PUT /subscriptions` | Turista | Descontinuado; 410, não usar |

Cadastro exige `name`, `surname`, `email`, `password`, `phone`, `country_of_origin`, **exatamente um** entre `cpf` e `passport`, `consent_version: "1"`, `accept_terms: true`, `accept_privacy: true`. `category_ids` é opcional, padrão lista vazia, máximo 100. Nome/sobrenome: 1–120; telefone: 5–40; país: 2–120; senha segue a regra da seção 6. Não inventar a lista de categorias: consultar o catálogo. Para editar interesses, usar Auth como fonte de verdade, sem esperar atualização imediata da projeção de inscrições.

### 11.2 Visitas, inscrições e crédito

| Método / caminho | Entrada | Sucesso |
| --- | --- | --- |
| `POST /visits` | `{tourist_spot_id, latitude, longitude, accuracy_m}` | 201 com crédito confirmado; 202 com crédito pendente; 200 se visita já validada |
| `GET /visits` | — | `{items: Visit[], total}`; somente validadas |
| `GET /visits/{spot_id}` | ID do ponto | `Visit` ou 404 |
| `POST /routes/{route_id}/enrollments` | — | 201, `Enrollment` + estado da recompensa |
| `GET /enrollments` | — | `{items: Enrollment[], total}` |
| `GET /enrollments/{route_id}` | **ID da rota**, não da inscrição | `Enrollment` |
| `DELETE /routes/{route_id}/enrollments` | — | 204; desistência |
| `DELETE /enrollments/{route_id}` | Alias de desistência | 204 |
| `GET /reward-operations/{operation_id}` | — | Estado da recompensa |
| `POST /reward-operations/{operation_id}/retry` | — | Estado da recompensa, reenvio seguro da operação existente |
| `GET /me/balance` | — | `{balance: number, currency: "guarana"}` |

`Visit = {id, user_id, tourist_spot_id, status, distance_m, accuracy_m, occurred_at}`. Resposta de criação/repetição adiciona `already_visited` e estado de recompensa; nova visita também inclui `tolerance_m`. `Enrollment = {id, route_id, route_name, status, visited: string[], pending: string[], percent}`; estados incluem `in_progress`, `completed`, `withdrawn` (listas omitem desistências).

Estado de recompensa: `{reward_status: "confirmed"|"pending"|"not_applicable", operation_id: string|null, balance: number|null}`. Visita aceita não significa saldo confirmado: em pending, acompanhar a operação e reconsultar saldo quando confirmar. Não repetir check-in para fabricar crédito. Não chamar retry em operação sem ID.

GPS é necessário para nova visita; erros incluem `gps_unavailable`, `spot_closed` e a resposta de distância fora do raio. As coordenadas brutas do turista não são persistidas pelo fluxo. A Web não pode prometer validação por horário: o handler atual consulta snapshot que contém status/coordenadas/raio e não recebe agenda; essa divergência com a descrição geral do produto deve ser resolvida no backend antes de anunciar bloqueio por horário.

### 11.3 Resgate

| Método / caminho | Entrada | Sucesso |
| --- | --- | --- |
| `GET /coupons` | — | `{items: Coupon[]}`; somente turista |
| `POST /coupons/{coupon_id}/redemptions` | Sem corpo; header obrigatório `Idempotency-Key` | 201 novo resgate ou 200 repetição da mesma operação |
| `GET /me/coupons` | — | `{items: Redemption[]}` |

`Redemption = {id, coupon_id, partner_id, code, qr_svg, snapshot, cost, balance_after, status, issued_at, used_at, validated_by}`. Status `available|used`; `used_at` e `validated_by` podem ser nulos. Snapshot contém `title`, `benefit`, `conditions`, `partner_name`, `partner_cnpj`. `qr_svg` representa o código; tratar como imagem com isolamento adequado, sem inserir HTML arbitrário de outras fontes.

Gerar uma chave por intenção de resgate, 1–128 caracteres em `[A-Za-z0-9._:-]`, e preservá-la durante retries da mesma intenção/usuário/cupom. Nunca gerar nova chave apenas porque houve timeout. Mesma chave e mesmo cupom recuperam o resultado sem novo débito; mesma chave para outro cupom retorna `409 idempotency_conflict`. Outros 409: `already_redeemed`, `inactive_coupon`, `sold_out`, `insufficient_balance`. Cada turista resgata cada cupom apenas uma vez. Após sucesso, revalidar saldo, ofertas e cupons próprios.

### 11.4 Inbox, preferência e dispositivos

| Método / caminho | Entrada | Sucesso |
| --- | --- | --- |
| `GET /notifications` | — | `{items: Notification[], total}` |
| `PATCH /notifications/{notification_id}/read` | — | `Notification`, marcação repetível |
| `GET /notification-preferences` | — | `{enabled: boolean}`; padrão true |
| `PUT /notification-preferences` | `{enabled: boolean}` | Mesma estrutura |
| `GET /devices` | — | `{items: [{id, active, updated_at}]}` |
| `POST /devices` | `{token: string}`; 1–4096 caracteres | 201, `{id, active: true, updated_at}` |
| `DELETE /devices/{device_id}` | — | 204 |

`Notification = {id, kind, source_id, title, body, payload, created_at, read_at}`; `read_at` pode ser nulo. Interpretar tipos/payloads conhecidos para navegação; desconhecidos mantêm título/corpo sem executar instruções ou links arbitrários. Token ativo de dispositivo de outra conta gera `409 device_in_use`. Registro de dispositivos está ligado ao fluxo FCM existente; suporte de push no navegador/service worker não foi homologado e não é requisito do painel.

## 12. Consistência, cache e recuperação da interface

### 12.1 Política proposta de consultas

- Chaves de cache incluem domínio, ID, usuário e filtros/período. Limpar dados protegidos ao sair/trocar de usuário; nenhum cache econômico deve atravessar sessões.
- Carregar apenas consultas necessárias à tela. No dashboard, executar os widgets independentemente com deduplicação; evitar refetch de todos os widgets a cada renderização.
- Categorias podem usar cache mais longo; formulários revalidam opções ao abrir. Listas e detalhes administrativos são invalidados imediatamente após mutação confirmada.
- Não fazer polling padrão em todas as telas. Em operação push, atualização manual e, se necessário, intervalo proposto de 60 s apenas enquanto visível. Recompensas pendentes podem usar consultas espaçadas com backoff e limite de tentativas, respeitando o orçamento por IP.
- Para GET transitório, até duas novas tentativas com atraso crescente e jitter é uma política inicial de frontend, ajustável na homologação. Suspender ao ficar offline ou ocultar a tela. Não repetir 403/404/422.
- Não repetir automaticamente mutações de catálogo, validação, login ou refresh após resultado desconhecido. Reconsultar antes de nova decisão. Exceções explícitas: resgate com mesma chave e retry de operação de recompensa pelo ID existente.
- Usar cancelamento para leituras obsoletas, sem assumir que cancelar uma escrita no navegador cancela a transação no servidor.

### 12.2 Invalidação após ações

| Ação confirmada | Consultas a invalidar/reler |
| --- | --- |
| Salvar ponto/horários/status | Lista e detalhe de pontos; rotas afetadas quando status/remoção muda composição |
| Salvar/remover evento | Eventos administrativos e detalhe do ponto associado |
| Salvar/remover rota | Rotas administrativas; progresso turístico pode convergir depois |
| Salvar/desativar parceiro | Parceiros, opções de vínculo e cupons administrativos |
| Salvar/desativar usuário | Usuários; `/me` se o próprio cadastro foi editado |
| Salvar/desativar cupom | Lista administrativa e detalhe do cupom |
| Validar cupom | Resultado local confirmado; dashboards podem convergir depois, sem inventar endpoint de histórico |
| Retry push | Dead letters e contadores |

Toda tela deve contemplar carregamento, vazio, dados, erro recuperável e acesso negado. Formulários mostram erros junto aos campos, foco no primeiro erro, estado de envio e confirmação antes de remoção/fechamento permanente. Conteúdo de servidor é texto, não HTML confiável. Valores incompletos ou falha de um serviço não devem se transformar em zero silencioso.

## 13. Exemplos de integração encadeada

Valores de IDs abaixo são placeholders; usar os IDs retornados pela API. Credenciais de exemplo não devem entrar no código do frontend.

### 13.1 Login e criação de ponto

```http
POST /api/v1/session
Content-Type: application/json

{"email":"operador@example.com","password":"senha-fornecida-pelo-operador","panel":true}
```

Após `TokenResponse`, consultar `/me` e `/categories`. Criar o ponto:

```http
POST /api/v1/tourist-spots
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "name": "Ponto de demonstração",
  "description": "Descrição para homologação da integração.",
  "address": "Manaus, AM",
  "latitude": -3.13,
  "longitude": -60.02,
  "category_ids": ["<category_id>"],
  "duration_minutes": 60
}
```

Persistir o ID retornado no fluxo do formulário e depois enviar a agenda:

```http
PUT /api/v1/tourist-spots/<spot_id>/schedule
Authorization: Bearer <access_token>
Content-Type: application/json

{"schedule":[{"day_of_week":1,"opens_at":"09:00","closes_at":"17:00","all_day":false}]}
```

### 13.2 Criar cupom de parceiro existente

```http
POST /api/v1/coupons
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "partner_id": "<partner_id>",
  "title": "Benefício de demonstração",
  "benefit": "Benefício descrito pelo parceiro",
  "conditions": "Apresentar o código ao atendente",
  "cost": 10,
  "availability": 50
}
```

Listar com `GET /admin/coupons`, não com `GET /coupons`, que exige turista.

### 13.3 Dashboard com intervalo único

```http
GET /api/v1/dashboard/summary?period=custom&from=2026-12-01T04%3A00%3A00Z&to=2026-12-04T04%3A00%3A00Z
Authorization: Bearer <access_token>
```

Esse intervalo cobre 1–3 de dezembro no fuso padrão de Manaus. Reutilizar os mesmos parâmetros nos demais widgets e manter visível o período selecionado.

## 14. Lacunas e decisões de produto antes de ampliar o escopo

| Capacidade desejada | Situação atual | Decisão para a Web / evolução |
| --- | --- | --- |
| CRUD de categorias | Apenas leitura pública de ativas | Seletor de categorias; gestão exige novas rotas |
| Upload de imagem | Somente `image_url` | Campo URL; upload/storage é evolução |
| Senha esquecida, troca de senha, MFA | Sem rotas públicas nesse contrato | Não mostrar fluxo funcional fictício; projetar API antes de habilitar |
| Alterar papel de funcionário | PATCH não aceita `role` | Campo imutável após criação |
| Gerenciar turistas individualmente | Sem listagem administrativa geral | Não montar CRM de turistas com rotas de perfil próprio |
| Auditoria navegável | Registros internos existem; sem API de consulta | Não expor banco ou `/internal`; criar endpoint próprio se necessário |
| Paginação/busca administrativa no servidor | Ausente na maioria das listas | Filtrar localmente no volume inicial; medir payload e evoluir antes de escala |
| Detalhe admin de rota/evento/usuário | Ausente | Resolver pela lista ao abrir URL direta; priorizar endpoints específicos em evolução |
| Séries diárias/exportação de relatórios | Agregados; sem exportação dedicada | Mostrar agregados; eventual exportação local deve identificar o conjunto carregado |
| Histórico/consulta prévia de validações | Ausente | Validar e exibir resultado da transação atual |
| Campanhas e configuração de push | Apenas status/dead letters/retry | Operação limitada às rotas implementadas |
| Revogação instantânea global | Access JWT pode continuar válido até expiração | Documentar limite e avaliar revalidação centralizada |
| Check-in condicionado a agenda | Handler atual não consulta agenda | Não anunciar essa garantia; corrigir e testar backend em tarefa própria |
| Atualização em tempo real | Sem streaming | Atualização manual/revalidação controlada |
| Chatbot/RAG | Legado opcional, S7/S8 fora do núcleo | Fora do menu e do aceite desta entrega |

## 15. Plano de implementação por incrementos

As etapas são ordenadas por dependência, sem estimativas de prazo não validadas com a equipe. Cada etapa deve entregar telas utilizáveis e evidências de integração, não apenas componentes isolados.

| Etapa | Responsáveis | Entregáveis | Dependências e critério de saída |
| --- | --- | --- | --- |
| P0 — fixar contrato/ambiente | Backend + frontend | Registrar revisão, URLs, CORS, certificado, contas admin/fornecedor/turista e dados de homologação; guardar OpenAPI por serviço | Login via gateway no navegador e chamadas públicas/protegidas verificadas |
| P1 — fundação e sessão | Frontend | Cliente HTTP, modelos/adaptadores, erro normalizado, guards, layout por papel, login/perfil/logout e refresh único | Vários 401 concorrentes geram uma renovação; fornecedor não carrega endpoints admin; nenhuma credencial persistida |
| P2 — parceiros e equipe | Frontend + QA | Listas/formulários, desativação/reativação, criação de fornecedor vinculado | Parceiro criado antes do fornecedor; conflitos e auto-desativação tratados |
| P3 — catálogo | Frontend + QA | Pontos, horários/status, eventos, composição ordenada de rotas | Fluxo de salvamento parcial recuperável; datas/fuso corretos; registros inativos editáveis pelo endpoint apropriado |
| P4 — cupons e validação | Frontend + backend + QA | CRUD de cupons, tela admin/fornecedor com entrada manual e leitura QR quando disponível | Um uso confirmado; outro parceiro bloqueado; código já utilizado tratado; timeout não gera falso sucesso |
| P5 — indicadores | Frontend + QA | Cards, ranking, heatmap e distribuições com filtro comum e estados independentes | Totais conferidos com fixtures; sem série temporal inventada; percentuais e atribuição corretos |
| P6 — operação push | Frontend + backend | Status do provedor, dead letters e reprocessamento | Disabled visível, retry auditado/pendente e concorrência 409 tratados |
| P7 — homologar e liberar | Equipe + produto | Evidências ponta a ponta, acessibilidade, carga, recuperação de falhas e configuração de implantação | Critérios da seção 16 aprovados; pendências externas explicitadas |

Área turística Web, caso entre no escopo, é um incremento separado usando a seção 11: cadastro/consentimento → descoberta/interesses → visitas/progresso → saldo/resgates → inbox. Não usar conta admin para executar essas jornadas.

## 16. Validação e critérios de aceite

### 16.1 Contrato e testes de frontend

Construir fixtures a partir dos handlers/OpenAPI desta revisão, incluindo respostas sem `total`, respostas reduzidas de PATCH, 204, nulls e erros reais. Tipagem gerada não substitui testes para respostas `dict` ou sem `response_model`. Registrar mudanças de contrato na revisão conjunta backend/frontend.

| Cenário | Resultado exigido |
| --- | --- |
| Login admin/fornecedor/turista no painel | Destino correto para os dois primeiros; turista recebe rejeição |
| Sessão expira durante consultas simultâneas | Uma única renovação, par de tokens substituído, nenhuma reutilização concorrente do refresh |
| Refresh com resposta perdida ou inválida | Sem retry cego e sem loop; novo login |
| Sair/trocar usuário | Cache protegido limpo, nenhuma tela revela dados da sessão anterior |
| CORS/HTTPS e gateway | Origem correta, preflight aceita headers, request ID legível e erros não JSON tratados |
| Acesso direto a tela de edição | Carregamento por lista/detalhe disponível, inclusive registros inativos |
| Ponto salvo e agenda rejeitada | Informar sucesso parcial; reenviar só a agenda |
| Horário sobreposto e fechamento permanente | Erro de campo/conflito claro; não oferecer reabertura de estado terminal |
| Evento próximo da meia-noite | Offset preservado e apresentação no fuso da implantação |
| Rota com pontos repetidos/removidos | Rejeição tratada, ordem válida preservada e sem crédito calculado na Web |
| Fornecedor de parceiro errado/inativo | Validação bloqueada e mensagem contextual |
| Duas validações do mesmo código | No máximo um sucesso; outro resultado já utilizado, sem falso positivo |
| Alterar estoque de cupom | Quantidade interpretada como valor absoluto, não incremento |
| Dashboard vazio ou serviço indisponível | Zero/vazio diferenciados de falha; demais widgets continuam disponíveis |
| País/interesses | Denominador de turistas distintos; múltiplos interesses podem ultrapassar 100% |
| Retry de dead letter concorrente | 409 recuperável com reconsulta; pending não exibido como delivered |
| Fluxo turístico opcional | 202 de crédito pendente tratado; resgate repetido com mesma chave não debita novamente |

### 16.2 Integração real e evidências existentes

Executar os cenários ponta a ponta por **Kong HTTPS**, não apenas mocks ou TestClient, em ambiente de homologação com dados sintéticos. Os testes existentes de referência são:

- [Auth](../../tests/contract/test_auth_us1.py), [admin](../../tests/contract/test_admin_us2.py), [catálogo](../../tests/contract/test_catalog_read.py), [cupons](../../tests/contract/test_coupons_s5.py).
- [Insights](../../tests/contract/test_insights_us5.py), [notificações](../../tests/contract/test_notifications_us6.py), [jornada administrativa](../../tests/integration/test_us2_admin_journey.py), [S6 integrada](../../tests/integration/test_s6_delivery_analytics.py).
- [Segurança de sessão](../../tests/unit/test_session_security.py) e [RBAC](../../tests/unit/test_rbac.py).

Acessibilidade: navegação por teclado, foco após erro/modal, rótulos de campos, tabelas/gráficos com alternativa textual, mensagens de status legíveis e contraste. Validar carregamento direto das URLs da SPA, navegação voltar/avançar, expiração em formulário aberto e múltiplas abas.

Desempenho: medir chamadas reais por tela, peso das listas e p95 ponta a ponta sob carga representativa, sem contornar rate limit. A evidência S6 registrou p95 local de 1.177,17 ms com conexões reutilizadas, acima da meta de 500 ms; isso continua pendente e não deve ser apresentado como aceite de desempenho da Web. A homologação também deve contemplar falhas de serviços, atraso de projeção e ausência do provedor push.

**Definição de concluído:** telas do escopo disponíveis com os papéis corretos; contrato confirmado na revisão implantada; fluxos de erro/recuperação verificados; nenhuma dependência de endpoint inexistente ou interno; CORS/TLS e deploy Web/API configurados; evidências dos cenários registradas. Push real, carga e integração dos clientes são pendências explicitadas nos documentos S6, não resultados produzidos por este plano.

## 17. Fontes e manutenção

| Área | Fonte de implementação |
| --- | --- |
| Entrada pública, CORS e rate limit | [Kong](../../kong/kong.yml) |
| Sessões e perfis | [session.py](../../src/services/auth/app/api/session.py), [me.py](../../src/services/auth/app/api/me.py), [schemas](../../src/services/auth/app/schemas/auth_schemas.py) |
| Usuários e parceiros | [panel.py](../../src/services/auth/app/api/panel.py), [partners.py](../../src/services/benefits/app/api/partners.py) |
| Catálogo | [spots.py](../../src/services/catalog/app/api/spots.py), [spots_admin.py](../../src/services/catalog/app/api/spots_admin.py), [events.py](../../src/services/catalog/app/api/events.py), [routes.py](../../src/services/catalog/app/api/routes.py) |
| Cupons | [API](../../src/services/benefits/app/api/coupons.py), [schemas](../../src/services/benefits/app/schemas/coupons.py), [regras](../../src/services/benefits/app/use_cases/coupons.py) |
| Analytics | [dashboard.py](../../src/services/insights/app/api/dashboard.py), [periods.py](../../src/services/insights/app/api/periods.py) |
| Push e inbox | [push.py](../../src/services/notifications/app/api/push.py), [notifications.py](../../src/services/notifications/app/api/notifications.py) |
| Visitas e inscrições | [visits.py](../../src/services/validation/app/api/visits.py), [enrollments.py](../../src/services/gamification/app/api/enrollments.py) |
| Segurança e erros | [security.py](../../src/shared/security.py), [rbac.py](../../src/shared/rbac.py), [errors.py](../../src/shared/errors.py) |
| Situação e limitações da entrega | [S3](../implementation/S3_BACKEND.md), [S4](../implementation/S4_BACKEND.md), [S5](../implementation/S5_BACKEND.md), [S6](../implementation/S6_BACKEND.md) |

Atualizar este contrato no mesmo trabalho que alterar método/path, campos, semântica, permissões ou erros usados pela Web. Evoluções devem ganhar testes de contrato e indicar compatibilidade; mudanças incompatíveis exigem migração coordenada e decisão explícita de versionamento. Manter o SHA de referência e a data do documento para evitar integrar o frontend contra documentação de outra entrega.
