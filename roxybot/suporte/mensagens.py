"""TEXTOS DA CENTRAL DE SUPORTE. Este é o arquivo para editar.

Mais fácil ainda: no Discord, use !editar e escolha Suporte: painel. Muda na hora, sem deploy.
O que for salvo por lá tem prioridade sobre este arquivo.

COMO EDITAR AQUI
  1. Mude só o que está entre as aspas triplas.
  2. No ticket, cada bloco é uma seção do cartão. As linhas de separação aparecem sozinhas.
  3. Não apague as palavras entre chaves, como {usuario}: a Roxy troca cada uma na hora.
     No painel:  {servidor}  {categorias}
     No ticket:  {servidor}  {icone}  {categoria}  {usuario}  {protocolo}  {responsavel}
                 {etapa}  {equipe}  {orientacao}  {respostas}

"""

from dataclasses import dataclass


PAINEL = """\
## <a:lucid_007:1588010275804684328> __Suporte__ __da__ __Connect Club__
Precisa de ajuda? Selecione o assunto abaixo e nossa equipe acompanhará sua solicitação em um canal reservado.

**__CATEGORIAS__**
<a:lucidanimed:1588288345748938935> **Suporte** — Tirar dúvidas ou resolver um erro.
<a:lucidanimed:1588288345748938935> **Denúncias** — Relatar irregularidades.
<a:lucidanimed:1588288345748938935> **Pagamentos** — Resolver dúvidas ou problemas de compra.
<a:lucidanimed:1588288345748938935> **Outros assuntos** — Pedidos, ideias e demais solicita

**__HORÁRIOS__**
<a:lucidanimed:1588288345748938935> **Segunda** a **Sexta**: **10h às 22h**
<a:lucidanimed:1588288345748938935> **Sábado** e **Domingo**: **11h às 18h**

**__ANTES DE ABRIR__**
<a:lucidanimed:1588288345748938935> Informe os detalhes e anexe as provas necessárias.
<a:lucidanimed:1588288345748938935> Não envie senhas, códigos de acesso ou dados bancários.
<a:lucidanimed:1588288345748938935> Respeite as normas e aguarde o atendimento."""

# Como cada assunto aparece na lista. Usa {icone}, {nome} e {descricao}.
PAINEL_LINHA = "> `{icone}` **{nome}** — {descricao}."

# ─── CARTÃO DO TICKET ────────────────────────────────────────────────────

TICKET_TITULO = """\
## {icone} ┊ {categoria} ┊ {servidor}"""

TICKET_ACOMPANHAMENTO = """\
### Acompanhamento
> `🧾`**Protocolo** ➤ `{protocolo}`
> `👤` **Solicitante** ➤ {usuario}
> `🛡️` **Responsável** ➤ {responsavel}
> `📌` **Etapa** ➤ {etapa}
> `🔔` **Equipe** ➤ {equipe}"""

TICKET_RECADO = """\
Oi, {usuario}! Registrei seu atendimento. Acompanhe a etapa aqui em cima e converse com a equipe neste canal.
{orientacao}"""

TICKET_RESPOSTAS = """\
### O que você contou
{respostas}"""

# ─── MENU, ETAPAS E BOTÕES ───────────────────────────────────────────────

MENU = "Escolha o assunto do atendimento…"
SEM_RESPONSAVEL = "aguardando a equipe"
ETAPAS = {
    "fila": "⏳ Aguardando equipe",
    "atendendo": "💬 Em atendimento",
    "aguardando": "🕓 Aguardando solicitante",
}
BOTOES = {
    "assumir": ("Assumir", "🙋"),
    "chamar": ("Chamar Equipe", "🔔"),
    "fechar": ("Fechar", "🔒"),
    "gerenciar": ("Gerenciar", "🛠️"),
}


# ─── ASSUNTOS ────────────────────────────────────────────────────────────
# Para criar outro, copie um bloco inteiro, de "nome": Categoria( até ), e mude os textos.
# O nome à esquerda é interno: sem acento, sem espaço, e não mude depois de publicado.


@dataclass(frozen=True)
class Categoria:
    nome: str  # no menu e no painel
    icone: str  # um emoji comum
    descricao: str  # no menu e no painel, até 100 letras
    pergunta: str  # 1ª pergunta do formulário, até 45 letras
    exemplo: str  # texto apagado dentro do 1º campo, até 100 letras
    detalhes: str  # 2ª pergunta, até 45 letras
    dica: str  # texto apagado dentro do 2º campo, até 100 letras
    orientacao: str  # recado dentro do ticket


CATEGORIAS = {
    "suporte": Categoria(
        nome="Suporte",
        icone="<:suporte:1588807279950700604>",
        descricao="Tirar dúvidas ou resolver um erro",
        pergunta="Em que você precisa de ajuda?",
        exemplo="Ex. Não consigo acessar um canal",
        detalhes="O que aconteceu?",
        dica="Onde aconteceu? O que você já tentou fazer?",
        orientacao="Se apareceu uma mensagem de erro, envie um print com os dados pessoais ocultos.",
    ),
    "denuncias": Categoria(
        nome="Denúncias",
        icone="<:denuncias:1588807255925456926>",
        descricao="Relatar irregularidades",
        pergunta="Quem ou o que você quer denunciar?",
        exemplo="Nome, ID ou link da mensagem, se souber",
        detalhes="O que aconteceu e onde?",
        dica="Conte o que aconteceu e, se lembrar, informe a data e o canal.",
        orientacao="Envie as provas aqui. Não exponha a situação em canais públicos.",
    ),
    "pagamentos": Categoria(
        nome="Pagamentos",
        icone="<:pagamentos:1588807233368621170>",
        descricao="Resolver dúvidas ou problemas de compra",
        pergunta="Qual é o pedido ou produto?",
        exemplo="Número do pedido, se tiver, ou nome do produto",
        detalhes="Como podemos ajudar?",
        dica="Descreva a dúvida sem incluir dados pessoais ou bancários.",
        orientacao="Se enviar comprovante, oculte CPF, chave Pix, QR Code e dados bancários.",
    ),
    "outros": Categoria(
        nome="Outros assuntos",
        icone="<:duvidas:1588807208630616154>",
        descricao="Pedidos, ideias e demais solicitações",
        pergunta="Qual é o assunto?",
        exemplo="Resuma em poucas palavras",
        detalhes="Descreva o que você precisa",
        dica="Inclua os detalhes que vão ajudar a equipe a responder.",
        orientacao="Pode complementar seu pedido com exemplos, links ou imagens neste canal.",
    ),
}
