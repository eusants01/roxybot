# Roxy • Connect Club

A Roxy recebe quem chega ao Connect Club, apresenta os sorteios e os eventos e se despede de quem sai. Ela também mantém presença na call e alterna o status do perfil.

## Atualizar uma instalação existente

1. Preserve o `.env` e, se usar SQLite, o `roxybot.db`. Copie os arquivos da nova versão para a pasta do bot.
2. Com o ambiente virtual ativo, execute `python -m pip install -r requirements.txt` para incluir o suporte de voz. Se usar Docker, gere a imagem novamente.
3. Confira as permissões abaixo e reinicie uma única instância da Roxy com `python -m roxybot`.
4. Use `!teste-boasvindas` e `!teste-saida` para conferir os cartões nos respectivos canais. Esses comandos publicam mensagens de verdade.

Os textos personalizados continuam valendo.

## Onde editar cada coisa

**Pelo Discord, sem deploy:** use `!editar`, escolha a mensagem, toque em **Editar** e salve. A Roxy mostra a prévia e atualiza o painel publicado na hora. **Voltar ao original** desfaz. O comando é de quem tem **Gerenciar Servidor**, do Sants e do Queiroz.

- Emoji do servidor: escreva `:nome:`. Canal: escreva `#nome-do-canal`.
- Campo vazio volta ao texto original. Um `-` sozinho esconde a parte.
- Algumas mensagens trocam palavras entre chaves, como `{user}`. Se uma estiver errada, a Roxy avisa e não perde o que você escreveu.

**Pelo código:** os textos ficam no topo de cada arquivo, entre `TEXTOS PARA EDITAR` e `FIM DOS TEXTOS`. O que foi salvo com `!editar` tem prioridade sobre o arquivo.

| O que mudar | Arquivo |
| --- | --- |
| Boas-vindas e seus botões | `roxybot/cogs/boasvindas.py` |
| Saída | `roxybot/cogs/saida.py` |
| Painel de vantagens | `roxybot/cogs/vantagensbooster.py` |
| Mural e aviso de impulso | `roxybot/cogs/notificarbooster.py` |
| Painel de parcerias | `roxybot/cogs/parcerias.py` |
| Vitrine da loja | `roxybot/cogs/storeclub.py` |
| Termos da loja (só pelo código) | `roxybot/loja/termos.py` |
| Suporte: painel, ticket, menu e perguntas | `roxybot/suporte/mensagens.py` |
| Status do perfil | `roxybot/cogs/presenca.py` |
| Personalidade da Roxy | `roxybot/ia/personalidade.py` |
| Canais, Sants, Queiroz e gerência | `roxybot/equipe.py` |
| Banners | `assets/banners/` |

## Enquetes

- `!enquete` abre um formulário com pergunta, opções, duração, canal e respostas múltiplas.
- `!enquete Pergunta | opção 1 | opção 2` publica no próprio canal, por 1 dia.
- Também dá para pedir na conversa: "Roxy, faz uma enquete sobre o próximo evento no canal tal".
- `!encerrar-enquete` fecha antes do tempo. Responda à enquete ou use sozinho para fechar a última dela no canal.

Só cria quem pode **Gerenciar mensagens** no canal de destino. A Roxy precisa da permissão **Criar enquetes**. São enquetes nativas: o Discord não permite juntá-las com Componentes V2, e ele mesmo publica o resultado no fim.

## Central de Suporte

O painel de Componentes V2 usa o banner **Linha Direta**. O menu tem **Suporte**, **Denúncias**, **Pagamentos** e **Outros**. Cada opção abre um formulário próprio com duas perguntas. Parcerias continua no painel que já existia.

### Ativação e equipe

1. Atualize o projeto e reinicie a Roxy, preservando o ambiente e o banco. As tabelas de suporte são criadas na inicialização.
2. No canal de suporte, confira se a Roxy consegue ver o canal e o histórico, enviar mensagens, inserir links e anexar arquivos. Na categoria, confira também **Gerenciar canais** e **Gerenciar cargos** para criar os canais privados e configurar o acesso. Com **Gerenciar mensagens**, a Roxy apaga os comandos de configuração. Para receber alertas, os cargos precisam aceitar menções ou a Roxy precisa de permissão para mencioná-los.
3. Em um canal de gestão, use `!editar-suporte`. Em **Definir equipe**, escolha até cinco cargos de confiança. Eles terão acesso aos próximos tickets de **todas** as categorias, inclusive denúncias e pagamentos. Apenas administradores, Sants e Queiroz podem definir esses cargos. A seleção não muda o acesso aos tickets que já estão abertos.
4. Use `!painel-suporte` em qualquer canal do servidor. A Roxy publica em `1588738566945513575` e guarda o ID da mensagem. Repetir o comando atualiza a mesma mensagem. Se ela tiver sido apagada, a Roxy cria outra. Reiniciar o bot por si só não publica o painel.

A publicação e a edição de textos estão disponíveis para quem tem **Gerenciar servidor**, para os administradores e para os responsáveis cadastrados em `CHEFES`. Sem cargos selecionados, o atendimento cabe aos administradores e aos responsáveis. O solicitante sempre tem acesso ao próprio canal. O destino do painel está em `CANAL_SUPORTE_ID` em `roxybot/equipe.py`.

### Como editar as duas mensagens

Use `!editar` e escolha o painel ou o ticket, ou `!editar-suporte`, que também define a equipe. O painel muda na hora. O ticket vale para os próximos; em um já aberto, use **Gerenciar → Atualizar cartão**.

- No painel, `{servidor}` exibe o nome do servidor e `{categorias}` monta a lista de assuntos.
- No ticket, mantenha `{usuario}`, `{protocolo}`, `{responsavel}`, `{etapa}` e `{respostas}`. Também estão disponíveis `{icone}`, `{categoria}`, `{servidor}`, `{equipe}` e `{orientacao}`.
- As opções do menu, as perguntas dos formulários e os nomes dos botões ficam em `roxybot/suporte/mensagens.py`.

### Dentro do ticket

A Roxy cria um canal privado na mesma categoria do painel, envia o banner **Sinal Noturno** e exibe o protocolo, o solicitante, o responsável, a etapa, a equipe e as respostas. Cada pessoa pode ter um ticket aberto por categoria. Uma nova tentativa indica o canal já aberto. O menu e os controles do cartão continuam funcionando depois de reiniciar a Roxy.

- **Assumir** registra quem está atendendo e atualiza a etapa.
- **Chamar Equipe** avisa os cargos configurados ou, na ausência deles, os responsáveis disponíveis. O solicitante também pode usar este botão. Há um intervalo de cinco minutos entre chamadas por ticket.
- **Gerenciar** permite aguardar o membro, retomar o atendimento, devolver o ticket à fila, atualizar o cartão e baixar uma cópia privada das primeiras 1.000 mensagens em TXT. A cópia inclui os nomes dos anexos. Para guardar os arquivos originais, baixe-os à parte.
- **Fechar** pede confirmação à equipe. A confirmação apaga o canal e limpa as respostas do formulário no banco. Para guardar a conversa, use **Gerenciar → Baixar conversa** antes de confirmar.

## Canais do Connect Club

| Uso | ID padrão | O que a Roxy faz |
| --- | --- | --- |
| Boas-vindas | `1400513168673079388` | Mostra o banner, o avatar e a saudação com menção ao novo membro. |
| Destaques das boas-vindas | `DESTAQUES` em `cogs/boasvindas.py` | Botões de Regras e Boosters no cartão de entrada. |
| Saída | `1567222080393711616` | Mostra o banner e o nome de quem saiu, sem notificações. |
| Call 24h | `1588289940846940270` | Entra com o microfone e o áudio desativados. |
| Mural de impulsos | `1588246830645383360` | Mostra o banner e avisa cada novo impulso, também com o banner. |
| Gerência | `1569747324840841436` | Canal onde a Roxy conversa no modo completo. |
| Benefícios Booster | `1588280258669445274` | Recebe o painel de vantagens enviado por `!painel-vantagens`. |
| Central de Suporte | `1588738566945513575` | Painel de atendimento e acesso aos formulários privados. |
| Informações de parceria | `1588003687245025382` | Publica benefícios e requisitos oficiais da parceria. |
| Solicitar parceria | `1588004311349207134` | Recebe o painel V2 e abre tickets privados. |
| Solicitações de parceria | `1588453817316278304` | Interno. Recebe o cartão de cada proposta, os avisos e as conversas encerradas. |
| Textos de parceria | `1588454337859026974` | Interno. Recebe cada texto e banner, para a equipe publicar ou pedir ajuste. |
| Parceiros | `1588004802003083364` | Recebe a divulgação que a equipe liberou. |
| Storeclub | `1588296527086878912` | Vitrine da loja. Os pedidos abrem na categoria `1588296145371791420`. |
| Registro de vendas | `1588718524753379561` | Interno. Recebe cada venda, cancelamento e mudança de cupom ou produto. |
| Comprovantes | `1588765538128236665` | Interno. Um comprovante por venda paga, atualizado na entrega e na devolução. |
| Promoções | `1588313446166953984` | Recebe um cupom só quando a chefia toca em **Divulgar cupom**. |
| Avaliações | `1588313371500085359` | Recebe a nota e o comentário de quem comprou. |

Os botões abrem os canais no Discord. Para cada destaque aparecer, o canal precisa existir no servidor. Dê aos novos membros acesso aos dois canais.

## Call e status rotativo

Mantenha o processo ativo em uma hospedagem sem suspensão. A Roxy tenta entrar na call assim que o Discord estiver pronto. Ela confere a conexão a cada 30 segundos e retorna se cair ou for movida. Se o Discord ainda estiver tentando reconectar, a Roxy aguarda uma verificação antes de substituir a sessão.

O status do perfil alterna entre cinco frases a cada 60 segundos. A rotação continua mesmo se a call estiver indisponível. Para personalizar esses recursos, edite `CANAL_VOZ_ID`, `FRASES`, `INTERVALO_VOZ` ou `INTERVALO_STATUS` em `roxybot/cogs/presenca.py`.

## Estrutura

```text
roxybot/
  .gitignore
  .env.example
  README.md
  requirements.txt
  Dockerfile
  assets/
    banners/
      boasvindas.png
      saida.png
      boosters.jpg          # vantagens, mural e avisos de impulso
      suporte_painel.png   # Linha Direta, na central
      suporte_ticket.png   # Sinal Noturno, nos canais privados
      parcerias.png         # painel de solicitação de parceria
      storeclub.png         # vitrine da loja e pedidos
  roxybot/
    cogs/
      boasvindas.py         # saudação, sorteios e entradas
      saida.py              # despedida e saídas
      presenca.py           # call e status rotativo
      vantagensbooster.py   # painel de benefícios dos dois níveis
      notificarbooster.py   # mural, avisos de impulso e teste
      suporte.py            # painel, abertura e atendimento em canais privados
      parcerias.py          # painel, tickets, decisão da equipe e prazos
      storeclub.py          # vitrine, pedidos, Pix e entrega
      storeclub_gestao.py   # cupons, produtos e resumo das vendas
      storeclub_testes.py   # comandos de teste da loja
      conversa.py           # quando ela responde, canais, chefes e teto de gasto
      moderacao.py          # pedidos, botões e fichas
      protecao.py           # spam, golpe e raid
      registro.py           # mensagens apagadas, punições e cargos
      relatorio.py          # resumo semanal
      editor.py             # !editar: muda os textos pelo Discord
      enquetes.py           # enquetes nativas do Discord
      erros.py              # resposta para qualquer erro de comando
      setup.py              # configuração e comandos gerais
    textos.py               # textos editáveis: guarda, confere e completa
    equipe.py               # IDs da gerência, do Sants e do Queiroz
    moderacao/
      deteccao.py           # reconhece spam, golpe e raid
      casos.py              # medidas e histórico no banco
      cartoes.py            # cartões e botões
    loja/
      banco.py              # pedidos, cupons e produtos
      cartoes.py            # cartões, botões e formulários
      equipe.py             # cargos de vendas e quem administra
      dinheiro.py           # leitura e conta dos valores
      efi.py                # conversa com a API Pix do Efí Bank
      caixa.py              # confere pagamentos e derruba cobranças
      qrcode.py             # imagem do QR Code
      termos.py             # termos da loja
    suporte/
      mensagens.py          # textos das mensagens, menu, perguntas e símbolos
      cartoes.py            # painel, formulários e botões
      banco.py              # configurações e atendimentos
    parcerias/
      propostas.py          # dados e etapas no banco
      convites.py           # confere o convite no Discord
      atendente.py          # instruções da Roxy no ticket, leitura e conferência
      divulgacao.py         # texto e banner do parceiro, antes de publicar
      cartoes.py            # cartões, botões e formulários
    ia/
      personalidade.py      # quem ela é, como fala e seus limites
      conhecimento.py       # o que ela sabe do servidor
      ferramentas.py        # o que ela consegue fazer na conversa
      sotaques.py           # sotaques de todos os estados e de Portugal
      memoria.py            # lembranças, rancor, resumos, lembretes e gastos
      cerebro.py            # OpenAI: modelos, cache, custo e falhas
    utils/
      componentes.py        # cartões em Componentes V2
      envio.py              # envio de boas-vindas e saída
      texto.py              # leitura e divisão de mensagens
      membros.py            # acha pessoas e cargos pelo nome
      paineis_booster.py    # banner Booster e publicação dos painéis
    config.py               # variáveis de ambiente
    database.py             # sessões e operações com o banco
    models.py               # tabelas do banco
    main.py                 # inicialização do bot
```

Todas as mensagens usam **Componentes V2** (`LayoutView`), menos as enquetes, que o Discord não aceita nesse formato. Para criar uma mensagem editável, declare uma `Mensagem` no cog e devolva-a em `editaveis()`: ela aparece sozinha no `!editar`. Para responder a um comando, chame `responder()` de `utils/componentes.py`.

Os banners ficam somente em `assets/banners/`, na raiz do projeto. O `boosters.jpg` aparece no painel de vantagens, no mural e em cada aviso de impulso. Se trocar a extensão de um banner, atualize também o nome no código: `BANNER_BOOSTERS` em `utils/paineis_booster.py` ou `BANNER` em `cogs/boasvindas.py` e `cogs/saida.py`. O Railway só consegue usar os arquivos incluídos no Git e enviados no deploy; confirme que o banner novo não aparece como arquivo não rastreado antes de publicar.

O painel de vantagens só é enviado por `!painel-vantagens`. Se ele já existir no canal, o comando atualiza a mensagem em vez de publicar outra.

Não crie tratamento de erro dentro dos cogs: `cogs/erros.py` responde por todos os comandos.

## Administração

Os comandos abaixo só respondem no canal da gerência, exceto `!configurar-registro`.

| Recurso | Como funciona |
| --- | --- |
| Proteção | Apaga link de golpe, mensagem repetida, espalhada ou em enxurrada e menção em massa, e avisa a gerência com botões. Avisa também quando parece raid. Quem tem **Gerenciar mensagens** fica de fora. |
| Modos | `!protecao avisar` (padrão: ninguém é castigado sem alguém apertar o botão), `automatico` (castiga na hora e pausa convites no raid) ou `desligada` |
| Convites de outros servidores | Liberados. Para barrar: `!protecao convites bloquear` |
| Medidas | “Roxy, castiga o fulano por 1 hora, fez spam” abre um pedido. Só Sants ou Queiroz confirmam, em até 7 dias. Serve para advertir, castigar, tirar castigo, expulsar, banir e desbanir |
| Histórico | `!ficha @membro` e `!pedidos` |
| Relatório | `!relatorio [dias]`, e toda segunda às 10h no canal da gerência |
| Registro | `!configurar-registro #canal` guarda mensagens apagadas e editadas, punições, cargos e canais. Conversas da gerência ficam de fora |

Permissões necessárias no servidor: Gerenciar mensagens, Castigar membros, Expulsar membros, Banir membros, Gerenciar servidor e Ver registro de auditoria. O cargo da Roxy precisa ficar acima dos cargos que ela vai moderar. `!protecao` mostra o que falta. As parcerias pedem também Gerenciar canais e Gerenciar cargos.

Os limites de spam e raid ficam no topo de `moderacao/deteccao.py`; os IDs da equipe e do canal, em `equipe.py`.

## Conversar com a Roxy

A Roxy responde na gerência, e nos canais liberados com `!canais-roxy`, quando alguém diz o nome dela, a menciona ou responde uma mensagem dela. Depois de responder, ela continua ouvindo a mesma pessoa por 90 segundos.

1. No Railway, abra **Roxy Bot > Variables** e crie `OPENAI_API_KEY`. Nunca coloque a chave no código: este repositório é público.
2. Opcional: `ROXY_ORCAMENTO_DIA` muda o teto diário de gasto, em dólar. O padrão é 1. Com 75% gastos, ela troca para o modelo mais barato; com 100%, para de responder até o dia seguinte.

| Para | Faça |
| --- | --- |
| Ensinar algo do servidor | Sants ou Queiroz: “Roxy, aprende que o evento é toda sexta às 20h” |
| Mencionar alguém | “Roxy, chama a Bia pra ver isso” (até 5 pessoas; cargos, só Sants e Queiroz) |
| Sortear | “Roxy, sorteia 2 boosters”, “sorteia quem tá na call”, “cara ou coroa?” |
| Lembrar alguém | “Roxy, lembra o Pedro de abrir a call às 20h” |
| Trocar o sotaque | Sants ou Queiroz: “Roxy, fala baiano” ou `!sotaque baiano forte`. Também: `surpresa` (um por dia, o padrão) e `neutro` |
| Ver ou apagar ensinamentos | `!ensinamentos` ou `!ensinamentos apagar número` |
| Deixar ela contar um ensinamento aos membros | “Roxy, aprende e pode contar pra todo mundo que...” ou `!ensinamentos publicar número`. Para voltar atrás, `ocultar` |
| Ver estado, gasto e última falha | `!roxy-ia` |
| Ligar ou desligar a conversa | Sants ou Queiroz: `!roxy-ia ligar` ou `!roxy-ia desligar` |
| Ver, apagar ou desligar as próprias lembranças | `!memorias`, `!memorias apagar` ou `!memorias desligar` |
| Liberar ou fechar um canal | Sants ou Queiroz, na gerência: `!canais-roxy liberar #canal` ou `!canais-roxy remover #canal`. Aceita vários de uma vez |
| Mudar o jeito dela | Edite `JEITO`, em `ia/personalidade.py`. O que muda entre a gerência e os canais abertos fica em `GERENCIA` e `PUBLICO` |

**Nos canais liberados**

| | Gerência | Canais liberados |
| --- | --- | --- |
| Jeito | Completo | A mesma zoeira, sem palavrão e com cuidados para um público jovem |
| Ensinamentos | Todos | Só os marcados com 🌐 em `!ensinamentos` |
| Lembranças de cada pessoa | Todas | Só as que nasceram em canal liberado |
| Ferramentas | Todas | Conversa, busca na web, sorteio, lembrete para si, menção (até 2 pessoas), dados públicos do servidor |
| Limites | Orçamento do dia | 10 respostas por pessoa a cada 10 minutos, até 60% do orçamento do dia |

Ao ser liberada, ela se apresenta no canal, diz que é uma IA e explica o `!memorias`, que também funciona ali. Ela recusa canais +18, tickets e os canais internos de parceria. Os limites ficam no topo de `cogs/conversa.py`.

**Como ela economiza**

| O quê | Como |
| --- | --- |
| Modelos | `gpt-6.2-sol` na gerência, `gpt-6.1-terra` nos canais abertos e tickets, `gpt-6-luna` em resumos e buscas. Ficam no topo de `ia/cerebro.py` |
| Cache | A personalidade e as ferramentas ficam guardadas na OpenAI por 30 minutos, ou por 12 horas quando ela é chamada várias vezes no dia. O que foi ensinado fica em uma segunda parte, para um ensinamento novo não regravar tudo |
| Sem IA | Só "Roxy" ou "oi Roxy" recebe uma frase pronta (`CHAMOU_SO`). Risada ou emoji no meio do papo não gera resposta |
| Histórico | Vão as últimas 8 falas, cortadas, e até 12 lembranças de quem fala |

O texto de `ia/personalidade.py` e as descrições de `ia/ferramentas.py` são pagos em todo começo de conversa. Um teste reclama se eles crescerem demais. Emojis do servidor vão só pelo nome (`:nome:`), e o código troca pelo emoji. Emoji sem nome próprio, como `emoji_1432`, não entra na lista.

Se o crédito da OpenAI acabar, ela avisa a gerência uma vez por dia.

Vão para a OpenAI as mensagens dirigidas a ela, os anexos delas, a mensagem respondida, as lembranças de quem fala e os resumos de conversas anteriores. As outras mensagens do canal só vão quando alguém pede para ela ler ou resumir o que rolou. As conversas ficam três dias no banco; depois, restam só os resumos.

## Tickets de parceria

`!painel-parcerias` publica ou atualiza o painel em `1588004311349207134`. O painel aponta para as informações oficiais em `1588003687245025382` e abre um formulário com comunidade, link público, porte aproximado e proposta.

**No ticket**

- Cada pessoa mantém no máximo um ticket aberto. O canal é privado para o solicitante, administradores e cargos com **Gerenciar canais**, **Gerenciar servidor** ou **Gerenciar mensagens**.
- A Roxy confere o convite no Discord: se funciona, se expira, quantos membros tem e quando o servidor foi criado.
- Ela conversa direto no canal, com a proposta e a conversa inteiras em mãos, e anota o que falta. Benefícios e requisitos são lidos do canal de informações; uma mudança lá vale em até dez minutos.
- Ela não aprova, não recusa e não promete nada. Quando alguém da equipe escreve ou usa **Assumir**, ela só fala se for chamada pelo nome.

**No canal de solicitações**

- Cada proposta tem um único cartão, atualizado sozinho, com os dados, a conferência do convite, as propostas anteriores e a leitura da Roxy. Nada disso aparece no ticket.
- **Aprovar** e **Recusar** pedem um recado, que vai para o ticket. A recusa encerra o ticket; a aprovação passa para a divulgação.
- Ao encerrar, a conversa vai para este canal em um arquivo de texto e o solicitante não escreve mais. **Apagar canal** remove o ticket.
- Na gerência, pergunte à Roxy "como estão as parcerias?" ou pelo número de uma delas.

**Divulgação**

1. Com a parceria aprovada, a Roxy pede o texto do servidor e um banner no ticket, ou usa o que já foi enviado. O texto pode vir em várias mensagens, em bloco de código ou em arquivo `.txt`, com até 3.000 caracteres.
2. Ela lê o texto e a imagem, e o código confere se os convites funcionam e são do servidor aprovado.
3. Tudo vai para o canal de textos: a prévia com o banner e o parecer dela. Golpe, conteúdo impróprio, convite de outro servidor ou banner que ela não conseguiu ver aparecem como alerta. Nada sai sem a equipe.
4. **Publicar** envia a divulgação ao canal de parceiros, com o texto original, o banner e um botão para entrar no servidor. Depois a Roxy avisa no ticket e encerra o atendimento. **Pedir ajuste** leva o recado de vocês ao ticket.
5. Se a pessoa mandar uma correção antes, a versão nova substitui a prévia anterior.

Os dois canais internos mostram a avaliação de cada proposta: deixe-os visíveis só para a equipe. Se a Roxy não conseguir escrever em um deles, usa o da gerência.

Saem do texto as marcações `@everyone`, `@here` e de cargos, e os emojis de servidores em que a Roxy não está, que virariam só `:nome:`.

**Prazos**

| Situação | O que acontece |
|---|---|
| Triagem sem resposta do visitante por 24 horas | A Roxy lembra a pessoa no ticket. |
| Triagem sem resposta do visitante por 72 horas | O ticket é encerrado. |
| Parceria aprovada e sem texto por 24 horas | A Roxy lembra a pessoa uma vez. |
| Equipe sem responder por 24 horas | A Roxy cobra a equipe uma vez. |
| 40 respostas da Roxy no mesmo ticket | Só a equipe continua. |

Os prazos ficam no topo de `roxybot/cogs/parcerias.py`.

As mensagens e imagens do ticket, a proposta e o link vão para a OpenAI, e o cartão de abertura avisa isso à pessoa. Nada entra na memória de conversas da Roxy. Sem chave, com a IA desligada ou com o orçamento do dia gasto, o ticket abre do mesmo jeito e a equipe é chamada.

Permissões na categoria do painel: **Gerenciar canais**, **Gerenciar cargos**, **Ver canais**, **Enviar mensagens**, **Anexar arquivos**, **Usar emojis externos** e **Ler histórico**. Dê **Usar emojis externos** no cargo da Roxy, e não só no canal do painel; sem ela, o ticket mostra o nome do emoji em vez da imagem. Nos canais de solicitações, textos e parceiros: **Ver canal**, **Enviar mensagens**, **Anexar arquivos** e **Usar emojis externos**.

O painel e os cartões usam Componentes V2. A imagem precisa estar em `assets/banners/parcerias.png` na raiz do projeto. O comando `!painel-parcerias` atualiza a publicação registrada no banco em vez de criar painéis duplicados.

Para personalizar o painel, use `!editar` ou o topo de `roxybot/cogs/parcerias.py`. Os canais ficam em `roxybot/equipe.py`.

Sem o banner, o painel é publicado só com o texto e o comando avisa. Nesse caso, confirme que `assets/banners/parcerias.png` foi adicionado ao Git. Um arquivo que existe apenas no computador e aparece como não rastreado não chega ao Railway.

## Storeclub

`!painel-storeclub` publica ou atualiza a vitrine. Os textos mudam com `!editar` ou no topo de `cogs/storeclub.py`, e os termos ficam em `loja/termos.py`.

1. **Comprar** abre um formulário, pede o aceite dos termos e cria um canal privado, visto por quem pediu, Vendedor, Chefe de Vendas, Sants, Queiroz e administradores.
2. Um vendedor toca em **Assumir**, combina o valor e toca em **Gerar Pix**. O cliente recebe um QR Code só dele, que vence em 30 minutos.
3. A Roxy pergunta ao banco a cada poucos segundos. Quando o dinheiro cai, ela confirma a compra, registra a venda e avisa a equipe.
4. O vendedor entrega e toca em **Entreguei**. A pessoa pode avaliar. **Apagar canal** só funciona depois do fim, e a conversa fica salva em texto.

### Segurança do dinheiro

- Só o banco confirma um pagamento. Não existe botão, comando ou comprovante que faça isso, nem para Sants e Queiroz.
- A Roxy compara valor, chave e número do Pix antes de liberar. Se algo não bate, ela não confirma e chama Sants e Queiroz na gerência.
- O mesmo Pix nunca paga dois pedidos, e cada pagamento é anunciado uma vez só, mesmo com reinício ou deploy no meio.
- Pix trocado, vencido ou de pedido cancelado é derrubado no banco. Se alguém pagar antes disso, a gerência é avisada para devolver.
- A conta que recebe fica só no Railway. Ninguém troca a chave Pix pelo Discord.
- Vendedor não cobra menos que o preço com cupom e vantagem de apoiador; só a chefia. O limite por pedido é R$ 1.000,00 (`MAXIMO_POR_PEDIDO`).
- Chave ou código Pix mandado por outra pessoa no pedido gera um alerta para o cliente. Se veio da equipe, a gerência também é avisada.
- Nome e CPF de quem paga vêm do banco e são ignorados: não são guardados nem vão para o log.
- No modo de testes do banco, vendas reais ficam bloqueadas.

Cada venda paga gera um comprovante em `1588765538128236665`, com cliente, produto, vendedor, valores, datas, número do Pix e cobrança. Se os membros enxergarem esse canal, ele sai resumido, sem os códigos do banco.

A devolução é feita pelo app do Efí, por quem tem a conta. A Roxy percebe em até 6 horas e tira o valor do total. Ela não consegue enviar dinheiro.

### Ligar o Efí Bank

Quem faz isto é o dono da conta, no computador. **Nunca mande estes valores no Discord, no GitHub ou em conversas.**

1. Abra a conta no Efí Bank e ative a verificação em duas etapas.
2. Em **Pix → Minhas chaves**, cadastre uma chave **aleatória**.
3. Em **API → Criar aplicação**, habilite a **API Pix** em produção e marque só `cob.write` e `cob.read`. Não marque `pix.send`.
4. Copie o **Client ID** e o **Client Secret** de produção.
5. Em **API → Meus certificados**, crie um certificado de **produção** e baixe o `.p12`. O Efí só deixa baixar uma vez.
6. No PowerShell, troque o caminho e rode o comando abaixo. Ele copia o certificado em texto:

   ```powershell
   [Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\caminho\certificado.p12")) | Set-Clipboard
   ```

7. No Railway, abra a Roxy → **Variables** e crie:

   | Variável | Valor |
   | --- | --- |
   | `EFI_CLIENT_ID` | Client ID de produção |
   | `EFI_CLIENT_SECRET` | Client Secret de produção |
   | `EFI_CERTIFICADO` | O texto copiado no passo 6 |
   | `EFI_CHAVE_PIX` | A chave aleatória |
   | `LOJA_RESPONSAVEL` | Nome, CPF ou CNPJ, endereço e contato de quem vende. Aparece nos termos |

8. Guarde o `.p12` em um lugar seguro e apague-o da pasta de downloads.
9. Depois do deploy, use `!teste-pix`, `!teste-loja` e `!teste-pedido`.

Para treinar sem dinheiro, use as credenciais e o certificado de **homologação** com `EFI_AMBIENTE=homologacao`. Nele, só `!teste-pedido` cobra, e o banco aprova sozinho valores até R$ 10,00.

Se uma credencial vazar, apague a aplicação e o certificado no painel do Efí e crie outros.

### Comandos

| Comando | Quem usa | O que faz |
| --- | --- | --- |
| `!painel-storeclub` | Gerenciar Servidor ou chefia de vendas | Publica ou atualiza a vitrine e mostra o que falta |
| `!painel-cupons` | Chefia de vendas | Painel de cupons e produtos. Use em um canal interno |
| `!vendas [dias]` | Chefia de vendas | Total, vendedores, produtos, cupons e devoluções |
| `!pedido número` | Chefia de vendas | Situação, termos aceitos e número do Pix no extrato |
| `!comprovante número` | Chefia de vendas | Envia de novo o comprovante de uma venda |
| `!teste-loja` | Chefia de vendas | Confere canais, permissões, cargos, banner e certificado |
| `!teste-pix` | Chefia de vendas | Cria, consulta e cancela uma cobrança de R$ 0,01 no banco. Ninguém paga nada |
| `!teste-pedido [CÓDIGO]` | Chefia de vendas | Abre um pedido de R$ 1,00. O Pix é de verdade; a venda não soma e o cupom volta |
| `!teste-cupom CÓDIGO` | Chefia de vendas | Diz se o cupom funcionaria, sem gastar |
| `!teste-venda` | Chefia de vendas | Envia um registro e um comprovante de exemplo |

Chefia de vendas é só Sants, Queiroz e o cargo `1588300683617116251`. Nem administradores entram, e a regra é conferida a cada clique.

### Cupons

Cada cupom vale uma vez por pessoa. Ele pode ter limite total, validade e ser secreto (funciona, mas não aparece no botão **Cupom**). Adicionar de novo o mesmo código atualiza; remover e criar outra vez libera o uso para todos. Os descontos de Booster e Contribuidor Premium aparecem no pedido para o vendedor, sem entrar sozinhos na conta.

Permissões: Gerenciar canais, Gerenciar cargos, Gerenciar mensagens, Usar emojis externos e, se os cargos de vendas não forem mencionáveis, Mencionar everyone.

## Configurar no Discord

1. Ative **Server Members Intent** e **Message Content Intent** no Discord Developer Portal.
2. Nos canais de texto, permita ver canais, enviar mensagens, anexar arquivos e ler o histórico. Na call, libere **Ver canal** e **Conectar**. Permita o uso de emojis externos se o emoji personalizado for de outro servidor.
3. Para trocar os canais de destino, use os comandos abaixo.
   - `!configurar-boasvindas #canal`
   - `!configurar-saida #canal`
4. Para testar, use os comandos abaixo.
   - `!teste-boasvindas`
   - `!teste-saida`
   - `!teste-booster [@membro]` — publica uma notificação de teste no mural, marcada claramente como teste.
5. Use `!painel-vantagens` para enviar ou atualizar o painel de vantagens. O comando tem intervalo de 15 segundos. O cabeçalho do mural de impulsos é publicado uma única vez; se alguém apagar, ele não volta.
6. Novos impulsos são registrados automaticamente no mural. `!config-roxy` mostra os canais e `!ajuda-roxy` lista os comandos.

Os comandos de configuração e teste pedem a permissão **Gerenciar Servidor**. O prefixo padrão é `!` e pode ser alterado por `COMMAND_PREFIX`.

## Personalizar as mensagens

Use `!editar`. Os atalhos `!texto-boasvindas <texto>` e `!texto-saida <texto>` mudam só o corpo da mensagem, e `padrão` no lugar do texto volta ao original. Nas boas-vindas, na saída e no aviso de impulso, dá para usar estes campos:

| Campo | Resultado |
| --- | --- |
| `{user}` | Menção ao membro. Só as boas-vindas podem notificá-lo. |
| `{user_name}` | Nome exibido, sem menção. |
| `{server}` | Nome do servidor. |
| `{member_count}` | Quantidade atual de membros. |
| `{quando}` | Há quanto tempo foi o impulso. Só no aviso de impulso. |

## Rodar localmente no VS Code

Use Python 3.12.

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows (no Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env      # Linux/macOS: cp
```

Preencha `DISCORD_TOKEN` no arquivo `.env` e execute o comando na pasta do projeto.

```bash
python -m roxybot
```

O `.env` está no `.gitignore` e não deve ser enviado ao GitHub. No Railway, cadastre `DISCORD_TOKEN` como variável secreta e use a referência privada `Postgres.DATABASE_URL` na variável `DATABASE_URL` do serviço do bot.

## Banco de dados

Na primeira inicialização, o bot cria as tabelas necessárias no banco.

- `guild_settings`: canal de entrada, canal de saída por servidor.
- `textos_editados`: o que foi mudado com `!editar`.
- `member_events`: registros de entrada e saída com servidor, membro, nome exibido e horário.
- `mod_casos`: pedidos e medidas de moderação, com quem pediu e quem decidiu.
- `suporte_centrais` guarda o painel de suporte e os cargos de cada servidor.
- `suporte_atendimentos` guarda os protocolos, canais, etapas, atribuições e respostas de tickets ativos.
- `parcerias`: propostas, etapa, conferência do convite, leitura da Roxy e quem decidiu.
- `parceria_divulgacoes`: cada versão do texto de divulgação e onde ela foi publicada.
- `ia_*`: memória, vínculos, ensinamentos, lembretes e gastos da conversa.
- `panel_publications`: IDs das mensagens fixas de apoio, para impedir que os painéis se repitam após reinícios.

Os textos originais ficam nos arquivos. Na primeira vez que esta versão liga, o que estava em `welcome_template` e `leave_template` passa para `textos_editados`.

## Testes locais

Execute `python -m unittest discover -s tests -v` na pasta do projeto. Os testes simulam o Discord e usam um banco SQLite em memória. Eles dispensam token e não publicam mensagens.
