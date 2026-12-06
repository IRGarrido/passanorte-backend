# Android 1 — HTTPS e sessão

## Backend local

Abra o Docker Desktop. Na raiz do backend, prepare os secrets conforme o README e use o arquivo de ambiente do projeto. Exemplo para a configuração de desenvolvimento:

```powershell
docker compose --env-file .env.example up --build -d --wait --wait-timeout 180
docker compose --env-file .env.example up -d --no-deps --force-recreate --wait kong
.\.venv\Scripts\python.exe scripts/smoke_android1.py
```

O smoke usa a CA local, confere o roteamento pelo Kong e cria uma conta fictícia exclusiva a cada execução. Rode apenas em desenvolvimento. Reutilize a tela de cadastro ou o Swagger de Auth para criar uma conta de teste com credenciais conhecidas para o aplicativo.

## Android local

1. Com o emulador ou aparelho conectado por ADB, execute `adb devices` e `adb -s <serial> reverse tcp:8443 tcp:8443`. Use um serial por dispositivo.
2. Instale o certificado público `secrets/edge.crt` do Kong como certificado CA nas configurações de segurança do Android. O certificado local inclui `localhost` e a URL padrão do debug é `https://localhost:8443`.
3. Instale a variante debug pelo Android Studio ou rode `.\gradlew.bat :app:installDebug` com apenas um dispositivo conectado. Entre com o turista de teste.
4. Ao testar por rede em vez de ADB reverse, use `-PapiBaseUrl=https://<host>:<porta>` e um certificado cujo SAN corresponda ao host ou IP escolhido. O release exige `-PreleaseApiBaseUrl=https://<kong>` e confia nas CAs do sistema.

## Verificação em aparelho

### Status do HTTPS no release

- **Kong local:** teste comparativo concluído no emulador. O release exibiu erro de conexão e o login funcionou após reinstalar o debug. O Logcat não confirmou a causa exata da falha.
- **Kong de homologação:** login no release **pendente**. Retomar quando houver uma URL de homologação com certificado HTTPS confiável pelo Android.

- Abra a jornada autenticada, feche o processo e reabra o app. Confirme que a conta é preservada.
- Em ambiente de teste com access token de duração curta, deixe-o expirar e carregue telas que chamam a API em paralelo. Confirme uma única chamada de refresh e que as requisições com 401 repetem com o token atualizado.
- Simule indisponibilidade transitória durante o refresh e depois restabeleça o acesso. Confirme que o app recupera a sessão. Revogue o refresh no backend e confirme que o app volta ao login na próxima renovação recusada.
- Faça logout conectado para validar revogação no servidor. Repita offline para verificar o encerramento local. Entre com outra conta e confira que o botão Voltar e a navegação restaurada não recuperam telas da conta anterior.
- Teste o release contra uma origem com certificado do sistema válido e contra a mesma configuração local com CA de usuário. A segunda conexão deve falhar.
