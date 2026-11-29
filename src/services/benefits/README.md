# Benefícios

Autoridade sobre parceiros, cupons, carteiras e ledger de guaranás. O serviço usa o schema `benefits` e não acessa tabelas internas de outros domínios.

- [S4: créditos idempotentes e saldo](../../../docs/implementation/S4_BACKEND.md)
- [S5: catálogo, resgate atômico, QR e validação por parceiro](../../../docs/implementation/S5_BACKEND.md)

Swagger em desenvolvimento: `/docs/benefits` pelo Kong. Créditos exigem comandos internos assinados; débitos nascem exclusivamente de resgates. Fornecedores validam cupons do vínculo atual consultado no Auth.
