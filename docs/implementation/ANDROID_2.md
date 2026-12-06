# Android 2 — Cadastro, perfil e descoberta

O login usa o e-mail e a senha da conta PassaNorte. CPF e passaporte continuam no cadastro. O patch Android pressupõe as correções da Android 1, incluindo a tela de login por e-mail.

## Instalar no emulador

Na raiz de `passanorte-mobile`, com o emulador atual aberto:

```powershell
git apply ..\passanorte-backend\docs\implementation\passanorte-mobile-android2.patch
.\gradlew.bat :app:installDebug
```

Use o Kong e a configuração HTTPS já empregados na [Android 1](ANDROID_1.md). Os contratos do backend são os mesmos.

## Verificar a jornada

1. Cadastre dois turistas de teste, um com CPF e outro com passaporte. Tente também um documento inválido, um já cadastrado e um cadastro sem aceite. Confira a mensagem de cada falha.
2. Entre com o e-mail de cada conta e confira o perfil. Verifique que a interface aceita somente e-mail e senha para entrar.
3. Altere o nome e os interesses no Perfil. Reabra o app e confirme que ambos persistiram.
4. Use dois pontos abertos em categorias diferentes e com distâncias conhecidas, um ponto permanentemente fechado e eventos vigente e encerrado. Com localização permitida e interesses selecionados, verifique a relevância e a proximidade. Com localização negada, confira a busca, os filtros e a ordenação por nome.
5. Abra um ponto e confira endereço, horários, evento vigente, data, preço e abertura do mapa. Busque um nome inexistente e, em seguida, simule uma desconexão e use **Tentar novamente** após reconectar.

## Verificações de contrato

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/contract/test_auth_us1.py tests/contract/test_catalog_read.py
```

Os testes criam dados isolados para cadastro, sessão, perfil, interesses, categorias, pontos, ordenação e visibilidade de eventos.

## Agenda de eventos

A atualização [Agenda de eventos](passanorte-mobile-agenda-eventos.patch) liga **Ver evento** aos detalhes e permite percorrer a agenda com **Anterior** e **Próximo**. As datas do evento são exibidas no horário local de Manaus.

Na Home, alterne entre o evento de teste vigente e o segundo evento de teste. Abra os detalhes de ambos e confira descrição, início, término e ingresso. Use **Ver local** para abrir o Teatro Amazonas. O evento de teste encerrado deve ficar oculto na Home e no detalhe do ponto.

**Resultado.** A navegação e a abertura dos detalhes na agenda foram confirmadas pelo usuário no emulador. A API pelo Kong exibiu os dois eventos vigentes ou futuros e omitiu o evento encerrado.

## Horários e situação do ponto

O **Teatro Amazonas** e o **Museu da Amazônia (MUSA)** têm agendas semanais cadastradas no ambiente local. A agenda usa o fuso recebido do catálogo. Dias sem janela aparecem como **Sem horário cadastrado**. O selo de abertura segue o status administrativo que o backend devolve.

Na raiz de `passanorte-backend`, atualize o Catálogo para habilitar a consulta direta de pontos permanentemente fechados:

```powershell
docker compose --env-file .env.example up -d --build --wait catalog
docker compose --env-file .env.example up -d --no-deps --force-recreate --wait kong
```

Na raiz de `passanorte-mobile`, instale a atualização:

```powershell
git apply ..\passanorte-backend\docs\implementation\passanorte-mobile-horarios-status.patch
.\gradlew.bat :app:installDebug
```

1. Abra o Teatro Amazonas e o MUSA em **Descoberta**. Confira os sete dias, os intervalos, o fuso e os dias sem janela.
2. Salve um ponto de teste em **Minhas Rotas** enquanto ele estiver aberto. No painel, altere a situação desse ponto para **Fechado temporariamente**. Reabra o detalhe e confira o selo e a ausência do botão de check-in.
3. No painel, marque o mesmo ponto como **Fechado permanentemente**. Confira que ele desaparece da **Descoberta** e que o cartão salvo ainda abre o detalhe com o novo status. Use um ponto de teste sem participação em roteiros oficiais ativos, pois o fechamento pode retirá-lo desses roteiros.
