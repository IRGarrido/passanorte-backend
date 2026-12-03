# Acompanhamento — Insights

O backlog legado foi substituído pela S6. Contratos atuais: [README](README.md).

- Implementados: fatos com instante original, replay idempotente, períodos, totais conciliados, ranking, heatmap e distribuições por turistas distintos.
- Pendente S6.AC3: p95 externo 1.177 ms com 50 clientes, acima de 500 ms. Investigar gateway/transporte/gerador e repetir em homologação.
- P4: gráficos, Leaflet e homologação do painel React.
- Logins anteriores à fonte persistente da S6 permanecem na projeção histórica; não existe fonte Auth retroativa para reconstruí-los de forma independente.

[Evidências e limites](../../../docs/implementation/S6_BACKEND.md).
