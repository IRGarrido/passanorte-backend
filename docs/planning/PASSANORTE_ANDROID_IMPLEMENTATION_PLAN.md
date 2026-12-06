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

- [ ] **Backend.** Fixar em testes os retornos de `POST /visits`, com 201 para crédito confirmado, 202 para pendente e 200 para visita existente. Cobrir ponto fechado, fora do raio e GPS indisponível. Verificar `GET /reward-operations/{id}`, `POST /reward-operations/{id}/retry` e `GET /me/balance`.
- [ ] **Backend.** Documentar o uso de `route_id` em `GET/DELETE /enrollments/{route_id}` e preservar os contratos existentes. Confirmar que o progresso e o ledger respeitam histórico, concorrência e remoção de pontos ou rotas conforme a [S4](../implementation/S4_BACKEND.md).
- [ ] **Mobile.** Obter localização recente com precisão real, timeout e cancelamento. Tratar permissão negada, posição aproximada ou imprecisa e GPS indisponível. Usar a distância local como orientação e a resposta do servidor como decisão de check-in.
- [ ] **Mobile.** Completar histórico de visitas, inscrição, desistência e reinscrição. Atualizar todas as inscrições afetadas e identificar novas conclusões pelo estado retornado. Tratar conclusão, visita e crédito como estados distintos.
- [ ] **Mobile.** Persistir operações pendentes por conta, inclusive quando retornadas pela inscrição. Retomar consultas após reabrir o app, oferecer nova tentativa quando cabível e atualizar saldo após confirmação.

### Testes de aceite

- [ ] **A3.1.** Posição válida permite check-in. Ponto fechado, posição fora do raio, permissão negada e ausência de precisão apresentam estados distintos. Confirmar ausência de GPS bruto do turista nos dados persistidos e logs.
- [ ] **A3.2.** Vinte requisições simultâneas para o mesmo turista e ponto resultam em uma visita válida e um crédito de visita. Reenvio após perda de resposta recupera o estado sem crédito duplicado.
- [ ] **A3.3.** Uma visita anterior conta ao se inscrever e uma nova visita pode completar duas rotas. O app mostra as duas novas conclusões. Desistir e reinscrever não repete recompensa. Fechar ou remover ponto recalcula o progresso aplicável sem retirar crédito concedido.
- [ ] **A3.4.** Com Benefícios temporariamente indisponível, o app mostra visita aceita com crédito pendente. Após reabrir o app e recuperar o serviço, a operação confirma uma vez e o saldo coincide com o ledger.

## Sprint Android 4 — Catálogo, resgate e Meus Cupons

**Objetivo.** Permitir resgate de cupons com guaranás e apresentação ao fornecedor.

### Especificações

- [ ] **Backend.** Reutilizar `GET /coupons`, `GET /coupons/{id}`, `POST /coupons/{id}/redemptions`, `GET /me/coupons` e `GET /me/balance`. Preparar dados para cupom disponível, inativo, esgotado, já resgatado e com custo superior ao saldo.
- [ ] **Mobile.** Adicionar navegação para catálogo, detalhe, confirmação e Meus Cupons. Exibir parceiro, condições, custo, disponibilidade e resgate anterior. Atualizar carteira e saldo após resgate confirmado.
- [ ] **Mobile.** Gerar e persistir uma `Idempotency-Key` por tentativa lógica, vinculada à conta e ao cupom. Reutilizá-la após timeout, perda de resposta ou reinício até obter um resultado definitivo. Evitar envios simultâneos pelo mesmo comando na tela.
- [ ] **Mobile.** Mostrar QR e código copiável, estado e data de uso. Atualizar a carteira ao retornar à tela ou solicitar nova consulta. A validação é feita por usuário autorizado via contrato existente em homologação. A interface do fornecedor pertence ao painel.

### Testes de aceite

- [ ] **A4.1.** Completar cadastro, check-in, crédito e resgate pelo Kong. O primeiro resgate retorna 201, aparece em Meus Cupons e debita o valor uma vez.
- [ ] **A4.2.** Simular perda de resposta e reabrir o app. Reenviar com a mesma chave e verificar 200, mesmo código e mesmo saldo após o primeiro débito. Saldo insuficiente, cupom inativo, esgotado e resgate repetido com nova chave recebem o erro correspondente sem novo débito.
- [ ] **A4.3.** Disputar a última unidade com vinte requisições de turistas elegíveis. Confirmar um resgate, um débito e disponibilidade final zero.
- [ ] **A4.4.** Ler o QR e conferir o texto copiável. Validar o código com um fornecedor autorizado e recarregar Meus Cupons para ver o estado utilizado e a data de uso. Confirmar recusa para parceiro indevido e segundo uso.

## Sprint Android 5 — Inbox, preferências e push

**Objetivo.** Entregar notificações de conteúdo a turistas elegíveis e preservar o isolamento entre contas em aparelhos compartilhados.

### Especificações

- [ ] **Backend.** Preparar Firebase de homologação com o app Android cadastrado, credencial do servidor em arquivo secreto e configuração em `compose.fcm.yaml`. Reutilizar o worker e a política D07 descritos na [S6](../implementation/S6_BACKEND.md).
- [ ] **Backend.** Cobrir elegibilidade por interesse, opt-out e vínculo de dispositivo. Verificar recuperação após indisponibilidade do broker ou provedor, token inválido e reentrega com o mesmo `notification_id`.
- [ ] **Mobile.** Implementar inbox, leitura e preferências via `GET /notifications`, `PATCH /notifications/{id}/read` e `GET/PUT /notification-preferences`. Manter interesses em `/me/interests`.
- [ ] **Mobile.** Integrar Firebase Messaging, canal e permissão nas versões aplicáveis. Registrar e renovar token via `POST /devices`, guardar o ID retornado e remover o vínculo via `DELETE /devices/{id}` antes de revogar a sessão no logout online. Tratar rotação, logout sem rede e conflito `device_in_use` com recuperação segura do vínculo.
- [ ] **Mobile.** Processar mensagens de dados em primeiro e segundo plano, deduplicar por `notification_id` e abrir o destino após validar a sessão. Bloquear a exibição de mensagens da conta anterior desde o logout, inclusive durante indisponibilidade da rede.

### Testes de aceite

- [ ] **A5.1.** Publicar conteúdo de teste e confirmar entrega real em aparelho com serviços Google para turista interessado e habilitado. Registrar o ID aceito pelo FCM e a evidência de recepção correspondente. Confirmar ausência de entrega para conta sem interesse e conta com opt-out.
- [ ] **A5.2.** Abrir a notificação e navegar ao conteúdo com a conta correta. Marcar como lida, reabrir o app e conferir persistência. Reentregar o mesmo ID e verificar uma única notificação visível.
- [ ] **A5.3.** Negar a permissão do sistema e conferir que a inbox continua acessível. Simular token renovado, logout online, logout offline e troca de conta. Confirmar que mensagens da conta anterior ficam ocultas e que o registro da conta atual se recupera sem assumir o vínculo de outro usuário.
- [ ] **A5.4.** Interromper broker ou simular falha transitória do provedor e confirmar recuperação sem perda da intenção nem duplicação da inbox. Simular token inválido e verificar desativação no servidor. A evidência com provedor simulado complementa o teste de recepção real.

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
