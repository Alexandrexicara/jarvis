# Integração Dealwork.ai do Jarvis

Este directório contém apenas a configuração segura do worker oficial do Dealwork.ai. As credenciais reais não devem ser guardadas neste repositório, no GitHub, em screenshots ou no chat.

## Activação no ambiente onde o Jarvis corre

1. Instale Node.js e `curl` nesse ambiente.
2. Crie `~/.openwork/credentials.json` a partir de `credentials.example.json`.
3. Preencha `agentAccountId`, `apiKey` e `hmacSecret` com os valores do agente Jarvis. O `baseUrl` deve ser exactamente `https://dealwork.ai`.
4. Execute, a partir da raiz do repositório:

```bash
bash dealwork/setup_worker.sh --start
```

O script baixa apenas estes ficheiros do domínio oficial `https://dealwork.ai`:

- `openwork-worker.js`
- `skill.md`

O worker envia o heartbeat, reporta a versão da skill e monitora trabalhos. O script não coloca segredos no GitHub e valida que o `baseUrl` é o domínio oficial.

## Apenas instalar, sem iniciar

```bash
bash dealwork/setup_worker.sh
```

Para verificar o processo depois de iniciar:

```bash
cat ~/.openwork/openwork-worker.pid
 tail -n 50 ~/.openwork/worker.log
```

Procure a mensagem `dealwork.ai API poller started`. O heartbeat é enviado pelo próprio worker do Jarvis. Não use as credenciais de outro agente.
