# Serviço de Notificações — S6 / RF39

Inbox durável e push Android via FCM HTTP v1, alimentados pelo RabbitMQ. Interesses pertencem ao Auth (`PUT /me/interests`); este serviço sincroniza a projeção e consulta o contrato interno antes do envio. Conteúdo novo inclui pontos, rotas e eventos; conclusão de rota usa `route_completed`.

| Perfil | Endpoints |
| --- | --- |
| Turista | `GET /subscriptions`, `GET /notifications`, `PATCH /notifications/{id}/read` |
| Turista | `GET/PUT /notification-preferences`, `POST/GET /devices`, `DELETE /devices/{id}` |
| Admin | `GET /admin/push/status`, `GET /admin/push/dead-letters`, `POST /admin/push/dead-letters/{id}/retry` |

Altere interesses pelo Auth em `PUT /me/interests`; notificações oferece `GET /subscriptions` para consulta. Cada turista acessa somente seus dispositivos e notificações. Tokens são cifrados, não retornam nas respostas e expiram após 90 dias sem renovação. Opt-out impede novos envios. Inbox deduplica usuário/tipo/origem; entregas deduplicam notificação/dispositivo. Após até cinco tentativas com backoff, a falha fica disponível para reprocessamento administrativo auditado. Android precisa deduplicar pelo `notification_id`.

Use o Compose da raiz após gerar segredos e aplicar migrations. `PUSH_PROVIDER=disabled` é o padrão; habilite FCM com `compose.fcm.yaml` e credencial em arquivo secreto. Configuração validada inclui JWT RS256, banco do domínio, RabbitMQ, token interno e chave de cifragem.

[Operação, contratos, migrations, evidências e pendências](../../../docs/implementation/S6_BACKEND.md). Envio real depende de projeto Firebase e dispositivo de teste.
