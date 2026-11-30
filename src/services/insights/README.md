# Serviço de Insights — S6 / RF12–RF15

Projeções idempotentes de cadastros, logins turísticos, visitas, créditos, débitos e cupons recebidas pelo RabbitMQ. IDs e instantes vêm das fontes; dimensões são enriquecidas pelo contrato interno do Auth. Agregações consultam somente o schema de Insights. Listar o catálogo não registra login.

Todos os endpoints abaixo exigem `admin`. No Kong, acrescente o prefixo `/api/v1`:

| GET | Resultado |
| --- | --- |
| `/dashboard/summary` | Cadastros, logins, visitas, guaranás creditados e gastos |
| `/accesses` | Logins de turistas por período |
| `/rankings/tourist-spots` | Ranking com desempate estável por ID |
| `/heatmap` | Visitas e coordenadas dos pontos, com atribuição OSM |
| `/distributions/country-of-origin` | Turistas distintos que visitaram no período, por país |
| `/distributions/interests` | Mesma população, por interesses atuais; soma pode exceder 100% |

`period=day|week|month|year|custom|all`, padrão `month`. `custom` exige `from` e `to`; intervalo inclui início e exclui fim, usando o fuso configurado. Datas inválidas retornam 422. GPS contínuo dos turistas não é armazenado.

Use o Compose da raiz após preparar segredos e migrations. Configuração validada inclui JWT RS256, conexão do domínio, RabbitMQ e token interno. Fatos legados de `access_logs` permanecem no banco, mas não compõem os indicadores turísticos.

[Contratos, replay, reconciliação, operação e limites do aceite](../../../docs/implementation/S6_BACKEND.md). A meta de latência externa ainda não foi atingida no ensaio local.
