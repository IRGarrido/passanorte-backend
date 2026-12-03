# Gamificação — contrato atual

O contrato vigente está em [S4_BACKEND.md](../../../docs/implementation/S4_BACKEND.md).
Rotas pertencem ao Catálogo; inscrições, check-in, progresso e intenções de crédito pertencem à Gamificação.
Consultas de progresso não geram recompensas. Conclusões geram guaranás, sem brindes.

Na S5, `/prizes`, `/redeem-codes` e a validação de brindes permanecem removidos (404).
Os dados anteriores são preservados em tabelas `gamification.legacy_*`, inacessíveis ao runtime.
Cupons, resgates e validação por parceiro pertencem a Benefícios, conforme
[S5_BACKEND.md](../../../docs/implementation/S5_BACKEND.md).
