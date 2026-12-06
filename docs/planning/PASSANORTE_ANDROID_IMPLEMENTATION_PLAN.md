# Plano de implementação Android do PassaNorte

Este plano detalha a parte Android da P4 do [plano original](PASSANORTE_IMPLEMENTATION_PLAN.md), sobre os contratos do backend até S6. A numeração Android 1 a Android 6 é independente das sprints do plano original. O painel React e a integração definitiva do Guia IA seguem em suas respectivas frentes. O estado inicial de todos os aceites deste documento é pendente.

## Sequência e evidências

O turista entra no aplicativo exclusivamente com o e-mail e a senha da conta PassaNorte. CPF e passaporte são documentos de cadastro.

| Sprint | Entrega | Dependência |
| --- | --- | --- |
| Android 1 | Ambiente HTTPS e sessão | Stack de desenvolvimento disponível |
| Android 2 | Cadastro, perfil e descoberta | Android 1 |
| Android 3 | Check-in, rotas e saldo | Android 2 |
| Android 4 | Cupons e resgate | Android 3 |
| Android 5 | Inbox, preferências e push | Sessão e interesses das Android 1 e 2. A preparação do Firebase pode começar em paralelo |
| Android 6 | Acessibilidade e homologação | Android 1 a 5 |

Os caminhos da API abaixo são relativos a `/api/v1`, via Kong. Para cada aceite, registrar cenário, resultado esperado e observado, revisão de ambos os repositórios e ambiente utilizado. Nos testes de API, verificar status e corpo, ou ausência de corpo em 204, e efeitos persistidos quando houver escrita. Usar contas e conteúdo fictícios. Registrar evidências sem senhas, documentos, tokens, credenciais ou coordenadas brutas de turistas.

## Sprint Android 1 — Ambiente HTTPS e sessão

**Objetivo.** Instalar o app e autenticar um turista pelo Kong no emulador e no aparelho.

### Especificações

- [ ] **Backend.** Documentar inicialização da stack, URL HTTPS, certificado com nome ou IP compatível com a URL e configuração de acesso no emulador e aparelho. Preparar conta de teste e verificar gateway, TLS e roteamento dos serviços usados pelo Android.
- [ ] **Mobile.** Configurar a URL por variante no Gradle. Confinar a confiança na CA local ao debug. Usar o certificado válido do ambiente na distribuição.
- [ ] **Mobile.** Ajustar o Retrofit para enviar refresh token no corpo de `DELETE /session`. Reutilizar login, armazenamento local e renovação serializada. Renovar uma vez por expiração concorrente, preservar a sessão em falha transitória e encerrá-la quando a renovação for definitivamente recusada.
- [ ] **Mobile.** Excluir tokens do backup Android, limpar estado local no logout e isolar estado por conta, inclusive quando a conta muda durante uma requisição.

### Testes de aceite

- [ ] **A1.1.** Instalar e iniciar em Android API 24 e verificar conectividade HTTPS no emulador e no aparelho de homologação. Confirmar que o build de distribuição recusa um certificado local sem confiança.
- [ ] **A1.2.** Login válido abre a jornada autenticada e reabrir o app preserva a sessão. Credenciais erradas e JWT inválido recebem 401. Um turista autenticado recebe 403 em operação administrativa.
- [ ] **A1.3.** Solicitações simultâneas com access token vencido fazem uma renovação e concluem com o novo token. Falha transitória de rede permite nova tentativa. Refresh revogado devolve o app ao login.
- [ ] **A1.4.** Logout retorna 204 e o refresh anterior recebe 401 ao tentar renovar. Entrar em outra conta exibe somente o estado dessa conta.

## Sprint Android 2 — Cadastro, perfil e descoberta

**Objetivo.** Permitir que um turista se cadastre, atualize o perfil e encontre um ponto ou evento.

### Especificações

- [ ] **Backend.** Reutilizar os contratos de cadastro, perfil e catálogo. Preparar categorias, pontos abertos e fechados e eventos vigentes e encerrados. Cobrir validação, duplicidade, consentimento e regras de visibilidade e ordenação.
- [ ] **Mobile.** Completar cadastro com os campos do contrato, CPF ou passaporte e aceites vinculados à versão dos termos e da política de privacidade. Mapear erros de validação e identidade duplicada para os campos ou ações correspondentes.
- [ ] **Mobile.** Usar `GET/PATCH /me` e `GET/PUT /me/interests`. Usar categorias, busca, interesses e proximidade na descoberta. Preservar busca e ordenação por nome quando a localização estiver indisponível e a regra de relevância do catálogo indicar esse fallback.
- [ ] **Mobile.** Mostrar endereço, link de mapa e eventos vigentes com data e preço quando disponíveis. Tratar carregamento, lista vazia, falha e nova tentativa.
- [x] **Horários e situação do ponto (RF23).** Implementação disponível no patch [Horários e status](../implementation/passanorte-mobile-horarios-status.patch). Exibe as janelas semanais e o fuso do catálogo, distingue os três estados de funcionamento e oferece check-in apenas no estado aberto. O backend permite consultar pelo ID um ponto permanentemente fechado, como ao abrir um ponto salvo. A descoberta continua ocultando esse ponto. Instalação e aceite visual pendentes.

### Testes de aceite

- [ ] **A2.1.** Cadastrar turistas com CPF e passaporte em cenários separados. Confirmar que CPF inválido, identidade duplicada e aceite ausente produzem o erro de cadastro correspondente. Respostas e logs preservam a confidencialidade de senha e documento.
- [ ] **A2.2.** Editar perfil e interesses, reabrir o app e confirmar que os dados persistiram. Verificar os filtros e a relevância com dados conhecidos, com GPS disponível e negado.
- [ ] **A2.3.** Verificar que pontos permanentemente fechados ficam ocultos na descoberta e que eventos encerrados ficam ocultos das telas públicas. Abrir o detalhe de um ponto, conferir as janelas semanais, o fuso e os eventos, e abrir o endereço no mapa. Conferir a distinção entre fechamento temporário e permanente ao abrir um ponto salvo. Simular busca vazia e falha recuperável.
- [ ] **A2.4.** Entrar com o e-mail e a senha de cada conta e verificar o perfil correspondente. Confirmar que a tela oferece somente e-mail e senha e que tentativas de login com CPF ou passaporte cadastrado são recusadas.

## Sprint Android 3 — Check-in, rotas e saldo

**Objetivo.** Registrar visitas e mostrar progresso, conclusão e saldo conforme o estado do servidor.

### Especificações

- [x] **Backend.** Fixar em testes os retornos de `POST /visits`, com 201 para crédito confirmado, 202 para pendente e 200 para visita existente. Cobrir ponto fechado, fora do raio e GPS indisponível. Verificar `GET /reward-operations/{id}`, `POST /reward-operations/{id}/retry` e `GET /me/balance`.
- [x] **Backend.** Documentar o uso de `route_id` em `GET/DELETE /enrollments/{route_id}` e preservar os contratos existentes. Confirmar que o progresso e o ledger respeitam histórico, concorrência e remoção de pontos ou rotas conforme a [S4](../implementation/S4_BACKEND.md).
- [x] **Mobile.** Obter localização recente com precisão real, timeout e cancelamento. Tratar permissão negada, posição aproximada ou imprecisa e GPS indisponível. Usar a distância local como orientação e a resposta do servidor como decisão de check-in.
- [x] **Mobile.** Completar histórico de visitas, inscrição, desistência e reinscrição. Atualizar todas as inscrições afetadas e identificar novas conclusões pelo estado retornado. Tratar conclusão, visita e crédito como estados distintos.
- [x] **Mobile.** Persistir operações pendentes por conta, inclusive quando retornadas pela inscrição. Retomar consultas após reabrir o app, oferecer nova tentativa quando cabível e atualizar saldo após confirmação.

Código Android entregue em [passanorte-mobile-android3.patch](../implementation/passanorte-mobile-android3.patch). O backend recebeu testes do contrato e documentação OpenAPI.

### Testes de aceite

- [ ] **A3.1.** Posição válida permite check-in. Ponto fechado, posição fora do raio, permissão negada e ausência de precisão apresentam estados distintos. Confirmar ausência de GPS bruto do turista nos dados persistidos e logs.
- [x] **A3.2.** Vinte requisições simultâneas para o mesmo turista e ponto resultam em uma visita válida e um crédito de visita. Reenvio após perda de resposta recupera o estado sem crédito duplicado.
- [x] **A3.3.** Uma visita anterior conta ao se inscrever e uma nova visita pode completar duas rotas. O app mostra as duas novas conclusões. Desistir e reinscrever não repete recompensa. Fechar ou remover ponto recalcula o progresso aplicável sem retirar crédito concedido.
- [ ] **A3.4.** Com Benefícios temporariamente indisponível, o app mostra visita aceita com crédito pendente. Após reabrir o app e recuperar o serviço, a operação confirma uma vez e o saldo coincide com o ledger.

**Evidências.** O emulador mostrou Rota A e Rota B concluídas no mesmo check-in no Barollo, com 2/2 pontos em cada rota. Ambas apareceram como concluídas no histórico, que também mostrou as visitas ao Teatro Amazonas, ao MUSA e ao Barollo. O teste integrado cobre visitas anteriores, reinscrição sem novo crédito e recálculo após mudanças no catálogo.

**A3.1.** Check-in válido, posição fora do raio, GPS indisponível, permissão negada e localização aproximada foram testados no emulador. Uma leitura com precisão simulada de 5.000 m manteve a confirmação desativada. O teste integrado de check-in aceito e rejeitado verifica que as coordenadas brutas do turista não aparecem nos logs capturados nem são colunas da visita. Falta inspecionar os logs dos contêineres Kong e Gamificação.

**A3.4.** O backend passou com indisponibilidade simulada de Benefícios e recuperação idempotente. No emulador, um proxy de teste simulou a resposta 202 e manteve a operação pendente até depois de encerrar e reabrir o app. Minhas Rotas mostrou o crédito pendente com saldo 11. Após liberar a resposta de confirmação, a pendência sumiu, o saldo subiu para 12 e a API retornou uma única visita. O backend real já havia lançado o crédito antes de o proxy liberar a confirmação. Falta o ensaio ponta a ponta com interrupção real dos serviços. O Docker Engine negou acesso nesta sessão.

## Sprint Android 4 — Catálogo, resgate e Meus Cupons

**Objetivo.** Permitir resgate de cupons com guaranás e apresentação ao fornecedor.

### Especificações

- [ ] **Backend.** Reutilizar `GET /coupons`, `GET /coupons/{id}`, `POST /coupons/{id}/redemptions`, `GET /me/coupons` e `GET /me/balance`. Preparar dados para cupom disponível, inativo, esgotado, já resgatado e com custo superior ao saldo.
- [x] **Mobile.** Adicionar a aba Cupons à barra inferior, com navegação para catálogo, detalhe, confirmação e Meus Cupons. Exibir parceiro, condições, custo, disponibilidade e resgate anterior. Atualizar carteira e saldo após resgate confirmado.
- [x] **Mobile.** Gerar e persistir uma `Idempotency-Key` por tentativa lógica, vinculada à conta e ao cupom. Reutilizá-la após timeout, perda de resposta ou reinício até obter um resultado definitivo. Evitar envios simultâneos pelo mesmo comando na tela.
- [x] **Mobile.** Mostrar QR e código copiável, estado e data de uso. Atualizar a carteira ao retornar à tela ou solicitar nova consulta. A validação é feita por usuário autorizado via contrato existente em homologação. A interface do fornecedor pertence ao painel.

Código Android em [passanorte-mobile-android4.patch](../implementation/passanorte-mobile-android4.patch).

### Testes de aceite

- [x] **A4.1.** Completar cadastro, check-in, crédito e resgate pelo Kong. O primeiro resgate retorna 201, aparece em Meus Cupons e debita o valor uma vez.
- [x] **A4.2.** Simular perda de resposta e reabrir o app. Reenviar com a mesma chave e verificar 200, mesmo código e mesmo saldo após o primeiro débito. Saldo insuficiente, cupom inativo, esgotado e resgate repetido com nova chave recebem o erro correspondente sem novo débito.
- [x] **A4.3.** Disputar a última unidade com vinte requisições de turistas elegíveis. Confirmar um resgate, um débito e disponibilidade final zero.
- [ ] **A4.4.** Ler o QR e conferir o texto copiável. Validar o código com um fornecedor autorizado e recarregar Meus Cupons para ver o estado utilizado e a data de uso. Confirmar recusa para parceiro indevido e segundo uso.

**Pendência de homologação do A4.4.** A leitura do QR e a validação pelo fornecedor no painel web, seguidas da conferência do estado **Utilizado** e da data de uso no app, ficam para quando o painel estiver disponível para teste.

**Evidências.** O smoke S5 pelo Kong confirmou a jornada de cadastro, visita, crédito, resgate, novo envio com a mesma chave e validação pelo fornecedor. Também foram verificados os erros de cupom inativo, cupom esgotado, saldo insuficiente e resgate repetido com nova chave. No emulador, o usuário confirmou que o resgate de Android 4 - Disponível reduziu o saldo de 13 para 12 guaranás e que o cupom apareceu em Meus Cupons com QR e código copiável. No A4.2, a resposta 201 foi descartada após a confirmação no Kong. Depois de encerrar e reabrir o app, Retomar resgate pendente enviou a mesma chave e recebeu 200 com o mesmo código. O saldo passou de 12 para 11 no primeiro resgate e permaneceu em 11 na retomada, com uma única unidade em Meus Cupons.

## Sprint Android 5 — Inbox, preferências e push

**Objetivo.** Entregar notificações de conteúdo a turistas elegíveis e preservar o isolamento entre contas em aparelhos compartilhados.

### Especificações

- [ ] **Backend.** Preparar Firebase de homologação com o app Android cadastrado, credencial do servidor em arquivo secreto e configuração em `compose.fcm.yaml`. Reutilizar o worker e a política D07 descritos na [S6](../implementation/S6_BACKEND.md).
- [ ] **Backend.** Cobrir elegibilidade por interesse, opt-out e vínculo de dispositivo. Verificar recuperação após indisponibilidade do broker ou provedor, token inválido e reentrega com o mesmo `notification_id`.
- [x] **Mobile.** Implementar inbox, leitura e preferências via `GET /notifications`, `PATCH /notifications/{id}/read` e `GET/PUT /notification-preferences`. Manter interesses em `/me/interests`.
- [x] **Mobile.** Integrar Firebase Messaging, canal e permissão nas versões aplicáveis. Registrar e renovar token via `POST /devices`, guardar o ID retornado e remover o vínculo via `DELETE /devices/{id}` antes de revogar a sessão no logout online. Tratar rotação, logout sem rede e conflito `device_in_use` com recuperação segura do vínculo.
- [x] **Mobile.** Processar mensagens de dados em primeiro e segundo plano, deduplicar por `notification_id` e abrir o destino após validar a sessão. Bloquear a exibição de mensagens da conta anterior desde o logout, inclusive durante indisponibilidade da rede.

Código Android em [passanorte-mobile-android5.patch](../implementation/passanorte-mobile-android5.patch).

### Testes de aceite

- [x] **A5.1.** Publicar conteúdo de teste e confirmar entrega real em aparelho com serviços Google para turista interessado e habilitado. Registrar o ID aceito pelo FCM e a evidência de recepção correspondente. Confirmar ausência de entrega para conta sem interesse e conta com opt-out.
- [x] **A5.2.** Abrir a notificação e navegar ao conteúdo com a conta correta. Marcar como lida, reabrir o app e conferir persistência. Reentregar o mesmo ID e verificar uma única notificação visível.
- [x] **A5.3.** Negar a permissão do sistema e conferir que a inbox continua acessível. Simular token renovado, logout online, logout offline e troca de conta. Confirmar que mensagens da conta anterior ficam ocultas e que o registro da conta atual se recupera sem assumir o vínculo de outro usuário.
- [x] **A5.4.** Interromper broker ou simular falha transitória do provedor e confirmar recuperação sem perda da intenção nem duplicação da inbox. Simular token inválido e verificar desativação no servidor. A evidência com provedor simulado complementa o teste de recepção real.

**Configuração de homologação.** A inbox funciona na compilação Android padrão. Para habilitar o transporte FCM, coloque o `google-services.json` do app `br.edu.uea.passanorte` em `passanorte-mobile/app/` e compile com `./gradlew :app:assembleDebug -PfirebasePush=true`. No backend, aponte `FCM_CREDENTIALS_PATH` para o JSON da conta de serviço do mesmo projeto e inclua `compose.fcm.yaml`. A configuração e as credenciais ficam locais.

**Evidências.** Passaram 23 testes focados e o smoke S6 pelo Kong. Com duas contas fictícias, o Kong confirmou inbox isolada, recusa de leitura alheia, leitura repetida com o mesmo instante, conflito `device_in_use`, registro de um token sintético renovado, remoção do vínculo e revogação do refresh no logout. Os testes com provedor simulado cobriram elegibilidade, retentativa, reentrega idempotente e desativação de token inválido. No emulador, abrir pelo sino funcionou com a permissão de notificação negada. A leitura persistiu após reabrir, a preferência persistiu após atualizar e uma intenção com identificador de sessão anterior foi ignorada.

**Firebase no emulador.** O provedor real enviou o aviso do ponto A5 Push real c6d524d0. O Android registrou o aviso com ID `9505e3e6-f670-4b6b-8b2c-b035038c4156` no canal do PassaNorte. O toque abriu os detalhes do ponto. Com o recebimento desativado, o ponto A5 Opt-out de9a2f1a não gerou aviso no emulador e o contador de envios do FCM permaneceu igual. A preferência foi reativada ao final. Após aplicar [a correção do retorno à inbox](../implementation/passanorte-mobile-android5-push-voltar.patch), um segundo push real abriu A5 Retorno 9acc7ca8 e o botão Voltar retornou à inbox, onde o aviso apareceu como lido.

**Conta sem interesse.** Com FCM ativo, o ponto A5 Sem interesse 43e69a8f, da categoria Gastronomia, não gerou entrega para a conta que seguia Cultura. O controle A5 Controle c1ab122d, da categoria Cultura, aumentou o contador de envios e chegou ao emulador com ID `76ddebb3-274d-4a90-94c5-cc29041185b4`.

**Reentrega pelo Firebase.** Para a notificação `76ddebb3-274d-4a90-94c5-cc29041185b4`, o envio original foi aceito com ID `projects/passanorte-homologacao/messages/0:1796527321926049%611f9e65f9fd7ecd`. O reenvio do mesmo aviso recebeu o ID `projects/passanorte-homologacao/messages/0:1796527717386717%611f9e65f9fd7ecd` e retornou `sent`. O emulador manteve uma única entrada **Não lida** e nenhum segundo aviso ativo na barra.

**Troca de conta.** Depois de o usuário entrar na conta B no mesmo emulador, o ponto novo de Cultura A5 Conta B 458c2804 gerou um push. O toque abriu esse ponto e o aviso apareceu como **Lida** na inbox da conta B.

**Logout offline e renovação do vínculo.** O usuário saiu da conta A com o encaminhamento do backend interrompido, restaurou a conexão e entrou na conta B. O aviso A5 Controle c1ab122d da conta A não apareceu na inbox. Após a troca, o push A5 Logout offline aaac6b16 chegou ao emulador com ID `17757937-d7b3-446f-ab79-f775708adf0b` e abriu o ponto correto. A consulta ao banco confirmou duas entregas `sent` para a mesma conta B, com os IDs de dispositivo `41e30f28-20f2-4a35-880b-4f8370258a11` antes e `f35db5a1-4eb1-487c-8bde-1a5bceafdfaa` depois da troca offline.

**A5.4.** No ensaio local do usuário, o smoke S6 reportou recuperação da inbox após restaurar o RabbitMQ. O FCM ficou desabilitado durante esse ensaio. As falhas transitórias do provedor e o token inválido foram cobertos pelos testes automatizados do backend.

## Sprint Android 6 — Acessibilidade e homologação

**Objetivo.** Validar o Android sobre a stack integrada e reunir as evidências da P4 Android e dos aceites da S6 envolvidos.

### Especificações

- [ ] **Mobile.** Completar os recursos de texto pt-BR e en. Revisar navegação, ordem de foco, rótulos, erros e mudanças de estado com TalkBack. Garantir que o código textual do cupom seja acessível. Indicar indisponibilidade do Guia IA quando o serviço estiver desligado e manter o restante da navegação funcional.
- [ ] **Mobile.** Automatizar cenários de sessão, crédito pendente, reenvio de resgate e troca de conta. Executar a regressão com a stack real no emulador e em aparelho para os fluxos que dependem de GPS, QR e push.
- [ ] **Backend.** Repetir a medição de consultas simples sob 50 usuários simultâneos. Registrar p95 ponta a ponta, upstream, gateway, ambiente e massa de teste. Investigar o resultado histórico de 1.177,17 ms com conexões reutilizadas e manter o limite original de 500 ms.
- [ ] **Ambos.** Registrar resultados da jornada integrada e da sessão com cinco usuários, além de defeitos e itens pendentes. Manter evidências do painel React na frente correspondente.

### Testes de aceite

- [ ] **A6.1.** Percorrer cadastro, descoberta, check-in, saldo e cupons em pt-BR e en. Com TalkBack, verificar foco, nomes dos controles, mensagens de erro, feedback de operação pendente e acesso ao código do cupom.
- [ ] **A6.2.** Pelo menos quatro de cinco pessoas concluem cadastro → check-in sem ajuda. Registrar o resultado e os obstáculos observados individualmente.
- [ ] **A6.3.** Demonstrar cadastro → check-in → crédito → resgate → uso autorizado via Kong. Confirmar regressão de sessão e push recebido em aparelho. Repetir a navegação principal com o Guia IA indisponível.
- [ ] **A6.4.** Medir p95 ponta a ponta de até 500 ms para consultas simples com 50 usuários simultâneos e anexar o resultado. Registrar eventual reprovação como pendência da S6.
- [ ] **A6.5.** Consolidar evidências dos aceites Android 1 a 6, com a versão da stack e do APK, ambiente, aparelhos e resultados. Registrar aprovação da jornada Android após os aceites aplicáveis e a correção dos defeitos críticos ou altos.

### Evidências iniciais

O APK de depuração com Firebase foi compilado, passou nos testes unitários Android e foi instalado no emulador. A Home foi conferida em português e a navegação e os rótulos de Cupons em inglês. Com HTTP 503 simulado no Guia IA, o aplicativo mostrou o aviso de indisponibilidade e permitiu voltar à Home e consultar o saldo. A jornada completa no emulador, a validação com TalkBack, o teste em aparelho físico e as sessões com cinco usuários seguem pendentes.

- **A6.1.** A primeira entrega migra os rótulos da barra inferior, o saldo da Home, ações e feedback do check-in e os textos de Cupons para recursos em pt-BR e en. A barra expõe a aba selecionada, os estados de crédito e resgate são anunciáveis, e o código do cupom tem um rótulo textual próprio. A tradução das demais telas e a jornada com TalkBack seguem pendentes. Código em [passanorte-mobile-android6-inicial.patch](../implementation/passanorte-mobile-android6-inicial.patch).
- **A6.3.** O smoke S5 pelo Kong voltou a passar, incluindo cadastro, visita, crédito, resgate e uso autorizado. Passaram também 50 testes locais focados em autenticação, sessão, gamificação e notificações. A coleta local do arquivo de testes de cupons foi bloqueada pela ausência do pacote `segno` na venv. O fluxo de cupons foi exercitado pelo smoke com o backend em execução.
- **A6.4.** No Windows, contra a stack local via HTTPS/Kong, duas rodadas de 50 requisições simultâneas a `GET /api/v1/dashboard/summary?period=all` com conexões reutilizadas tiveram p95 de **646,14 ms** e **690,03 ms**, com 50 respostas bem-sucedidas em cada rodada e uma identidade administrativa. Na rodada detalhada, o p95 dos cabeçalhos foi **31 ms** no upstream e **2 ms** no proxy Kong. A massa incluiu 48 turistas, 62 logins e 37 visitas validadas. Os temporizadores não cobrem exatamente os mesmos intervalos. A diferença indica que vale medir separadamente o cliente, o TLS e o caminho até o Kong. O limite de **500 ms** segue pendente. Consulte [A6_4_LOCAL.json](../implementation/A6_4_LOCAL.json).
- **Reteste A6.4.** Em 6 de dezembro de 2026, a rodada local com conexões HTTPS reutilizadas teve 50 de 50 respostas bem-sucedidas, com uma identidade administrativa e p95 ponta a ponta de **590,07 ms**. O p95 a frio foi **683,67 ms**. O p95 informado nos cabeçalhos foi **23 ms** no upstream e **2 ms** no proxy Kong. A meta de **500 ms** segue pendente. Consulte [A6_4_RETEST.json](../implementation/A6_4_RETEST.json).
- **Otimização A6.4.** O Kong passou a oferecer HTTP/2 na configuração HTTPS. A sonda local oferece `--load --http2`, registra o protocolo negociado e exige HTTP/2 nesse modo. O modo padrão continua em HTTP/1.1 para comparação. A sonda conecta diretamente a localhost e ignora proxies do ambiente. A medição com HTTP/2 depende de recriar o Kong e instalar o extra `httpx[http2]` na venv de testes. O ganho e o aceite ainda precisam ser medidos.
- **Controle HTTP/1.1.** A sonda direta confirmou 50 de 50 respostas bem-sucedidas, com p95 de **720,11 ms** ponta a ponta, **17 ms** no upstream e **2 ms** no proxy. Consulte [A6_4_HTTP1.json](../implementation/A6_4_HTTP1.json).
- **Reteste HTTP/2.** A rodada confirmou HTTP/2 e 50 de 50 respostas bem-sucedidas. O p95 foi **557,93 ms** com conexões reutilizadas, **463,77 ms** a frio, **479 ms** no upstream e **2 ms** no proxy. A meta ainda está pendente. Consulte [A6_4_HTTP2.json](../implementation/A6_4_HTTP2.json). O próximo reteste avalia o pool de conexões do serviço insights ampliado de 5 para 12, com duas conexões de overflow.
- **Reteste HTTP/2 com pool de 12 conexões.** O p95 ponta a ponta com conexões reutilizadas ficou em **316,72 ms**, com 50 de 50 respostas bem-sucedidas, uma identidade administrativa e HTTP/2 confirmado. O resultado atende ao limite de 500 ms na sonda local. O p95 a frio foi de **845,49 ms**, com 50 respostas bem-sucedidas. O p95 do upstream foi 279 ms e o do proxy foi 1 ms. Consulte [A6_4_HTTP2_POOL12.json](../implementation/A6_4_HTTP2_POOL12.json).
