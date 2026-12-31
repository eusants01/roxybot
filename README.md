# Roxy • Connect Club

Bot do Connect Club. Esta etapa cuida das boas-vindas e da saída com banners próprios da Roxy, configuração por comando e armazenamento persistente.

## Estrutura

```text
assets/banners/
  boasvindas.png
  saida.png
roxybot/
  cogs/
    boasvindas.py     # título, mensagem, rodapé, banner e evento de entrada
    saida.py          # título, mensagem, rodapé, banner e evento de saída
    setup.py          # configuração, personalização e comandos de teste
  utils/
    componentes.py    # cartões em Componentes V2 (cor, avisos, layout)
    envio.py          # placeholders e envio no canal configurado
  config.py           # variáveis de ambiente
  database.py         # sessões e operações com o banco
  models.py           # somente as tabelas do banco
  main.py             # inicialização do bot
```

Todas as mensagens usam **Componentes V2** (`LayoutView`). Não use `discord.Embed` nem texto solto: para responder a um comando, chame `responder()` de `utils/componentes.py`.

## Configurar no Discord

1. Ative **Server Members Intent** e **Message Content Intent** no Discord Developer Portal.
2. Convide a Roxy com permissão para ver canais, enviar mensagens, incorporar links, anexar arquivos e ler o histórico.
3. Os canais padrão são o `CANAL_ID` de `cogs/boasvindas.py` e de `cogs/saida.py`. Para trocar pelo Discord:
   - `!configurar-boasvindas #canal`
   - `!configurar-saida #canal`
4. Envie testes reais:
   - `!teste-boasvindas`
   - `!teste-saida`
5. Use `!config-roxy` para ver os canais e o histórico, ou `!ajuda-roxy` para consultar os comandos.

Os comandos de configuração e teste pedem a permissão **Gerenciar Servidor**. O prefixo padrão é `!` e pode ser alterado por `COMMAND_PREFIX`.

## Personalizar as mensagens

Para mudar o padrão, edite `CANAL_ID`, `TITULO`, `MENSAGEM` e `RODAPE` no topo de `cogs/boasvindas.py` ou `cogs/saida.py`.

Para personalizar só um servidor, use `!texto-boasvindas <texto>` ou `!texto-saida <texto>`. Placeholders disponíveis:

- `{user}`: menção do membro na mensagem de boas-vindas.
- `{user_name}`: nome exibido, sem formatação de menção.
- `{server}`: nome do servidor.
- `{member_count}`: quantidade atual de membros.

## Rodar localmente no VS Code

Requer Python 3.12 ou compatível.

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows (no Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env      # Linux/macOS: cp
```

Preencha `DISCORD_TOKEN` no arquivo `.env` e execute na pasta do projeto:

```bash
python -m roxybot
```

O `.env` está no `.gitignore` e não deve ser enviado ao GitHub. No Railway, cadastre `DISCORD_TOKEN` como variável secreta e use a referência privada `Postgres.DATABASE_URL` na variável `DATABASE_URL` do serviço do bot.

## Banco de dados

Na primeira inicialização, o bot cria:

- `guild_settings`: canal de entrada, canal de saída e textos personalizáveis por servidor.
- `member_events`: registros de entrada e saída com servidor, membro, nome exibido e horário.

Os textos padrão ficam nos cogs, não no banco: `welcome_template` e `leave_template` só guardam textos personalizados e ficam vazios no resto. Na inicialização, textos padrão gravados por versões anteriores são limpos; os personalizados são preservados.

Para futuras alterações estruturais, use migrações versionadas em vez de editar o banco manualmente.
