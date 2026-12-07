# Chatbot Ollama e HTTPS local

Configure `LLM_PROVIDER=ollama` e, se o gateway exigir autenticação, `LLM_OLLAMA_API_KEY`. Ollama local não precisa de chave. O acesso a `host.docker.internal` é configurado apenas no contêiner do Chatbot.

Para o Android debug, confira e aplique `passanorte-mobile-local-tls-fix.patch` no repositório mobile com `git apply --check` e `git apply`. Copie somente o certificado público existente `secrets/edge.crt` para `app/src/debug/res/raw/edge_dev.crt`. Não regenere o certificado nem copie a chave privada. Use uma URL HTTPS cujo host conste no SAN do certificado; com `https://localhost:8443` no dispositivo, configure `adb reverse tcp:8443 tcp:8443`. O patch afeta somente a configuração de confiança do debug; o release continua usando as CAs do sistema.
