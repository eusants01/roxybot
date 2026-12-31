# Roxy • Connect Club

Bot do Connect Club, com boas-vindas e saída ilustradas pela Roxy. Esta primeira etapa inclui configuração por comando, testes reais e armazenamento persistente em PostgreSQL.

## O que já está incluído

- Mensagem de entrada e de saída, cada uma com banner próprio de 680×240.
- Canais configuráveis por servidor, sem IDs fixos no código.
- Comandos de teste que enviam a mensagem no canal configurado.
- Texto editável com `{user}`, `{user_name}`, `{server}` e `{member_count}`.
- PostgreSQL com configurações por servidor e registro de eventos de entrada/saída.
- Segredos somente por variáveis de ambiente; `.env` fica fora do Git.

## Configuração no Discord

1. Ative **Server Members Intent** e **Message Content Intent** na página do bot no Discord Developer Portal.
2. Convide a Roxy com permissões para ver os canais, enviar mensagens, incorporar links, anexar arquivos e ler o histórico.
3. No Discord, use `!configurar-boasvindas #canal` e `!configurar-saida #canal`.
4. Faça testes com `!teste-boasvindas` e `!teste-saida`.
5. Consulte `!ajuda-roxy` ou `!config-roxy`.

O prefixo padrão é `!`; ele pode ser alterado com `COMMAND_PREFIX`.

## Desenvolvimento local

Requer Python 3.12 ou compatível.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Preencha `DISCORD_TOKEN` no ambiente local e execute:

```bash
python -m roxybot
```

## Railway

O serviço do bot usa o `Dockerfile`. Defina `DISCORD_TOKEN` como variável secreta do serviço do bot. Configure `DATABASE_URL` como referência privada para `Postgres.DATABASE_URL`, sem copiar a senha para o código. O banco cria as tabelas `guild_settings` e `member_events` na primeira inicialização.

### Estrutura do banco

- `guild_settings`: IDs dos canais e textos personalizáveis por servidor.
- `member_events`: servidor, membro, tipo de evento, nome exibido e horário.

A criação automática de tabelas cobre a estrutura inicial. Para mudanças futuras de esquema, adotaremos migrações versionadas.
