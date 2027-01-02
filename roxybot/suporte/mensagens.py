"""TEXTOS DA CENTRAL DE SUPORTE. Este é o arquivo para editar.

Mais fácil ainda: no Discord, use !editar e escolha Suporte. Muda na hora, sem deploy.
O que for salvo por lá tem prioridade sobre este arquivo.

COMO EDITAR AQUI
  1. Mude só o que está entre as aspas triplas.
  2. Cada bloco é uma seção do cartão. As linhas de separação aparecem sozinhas.
  3. Não apague as palavras entre chaves, como {usuario}: a Roxy troca cada uma na hora.
     No painel:  {servidor}  {categorias}
     No ticket:  {servidor}  {icone}  {categoria}  {usuario}  {protocolo}  {responsavel}
                 {etapa}  {equipe}  {orientacao}  {respostas}

SÍMBOLOS PARA COPIAR
  ✦ ✧ ⋆ ˚ ₊ ⊹ ♡ ୨୧ ꒰ ꒱ ໒꒱    ┊ │ ╭ ╰ ├ ─ ┈ ➤ ↳ » • ・    ① ② ③ ④ ⑤    ☰ ✓ ✕ ⚠
"""

from dataclasses import dataclass

# ─── PAINEL PÚBLICO ──────────────────────────────────────────────────────

PAINEL_TITULO = """\
## ୨୧ ┊ Central de Suporte ┊ {servidor}
₊˚⊹ Oi! Eu sou a **Roxy**. 💜
╰┈➤ Me conta o que aconteceu e eu abro um canal privado pra você conversar com a equipe."""

PAINEL_ASSUNTOS = """\
### ✦ Qual é o assunto?
{categorias}"""

# Como cada assunto aparece na lista acima. Usa {icone}, {nome} e {descricao}.
PAINEL_LINHA = """\
{icone} ┊ **{nome}**
-# ╰ ↳ {descricao}"""

PAINEL_COMO = """\
### ✦ Como funciona
① ┊ Escolha o assunto no **menu** aqui embaixo.
② ┊ Preencha o **formulário**.
③ ┊ Entre no **canal** que eu vou te enviar. Tem prints? Pode anexar por lá."""

PAINEL_AVISO = """\
-# ⚠ ┊ Não envie senhas, códigos de acesso ou dados bancários."""

# ─── CARTÃO DO TICKET ────────────────────────────────────────────────────

TICKET_TITULO = """\
## {icone} ┊ {categoria} ┊ {servidor}"""

TICKET_ACOMPANHAMENTO = """\
### ✦ Acompanhamento
╭ 🧾 ┊ **Protocolo** ➤ `{protocolo}`
├ 👤 ┊ **Solicitante** ➤ {usuario}
├ 🛡️ ┊ **Responsável** ➤ {responsavel}
├ 📌 ┊ **Etapa** ➤ {etapa}
╰ 🔔 ┊ **Equipe** ➤ {equipe}"""

TICKET_RECADO = """\
₊˚⊹ Oi, {usuario}! Registrei seu atendimento. Acompanhe a etapa aqui em cima e converse com a equipe neste canal.
{orientacao}"""

TICKET_RESPOSTAS = """\
### ✦ O que você contou
{respostas}"""

# ─── MENU, ETAPAS E BOTÕES ───────────────────────────────────────────────

MENU = "✦ Escolha o assunto do atendimento…"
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
        icone="💬",
        descricao="Ajuda com dúvidas, erros ou problemas",
        pergunta="Em que você precisa de ajuda?",
        exemplo="Ex. Não consigo acessar um canal",
        detalhes="O que aconteceu?",
        dica="Onde aconteceu? O que você já tentou fazer?",
        orientacao="╰ ↳ Se apareceu uma mensagem de erro, envie um print com os dados pessoais ocultos.",
    ),
    "denuncias": Categoria(
        nome="Denúncias",
        icone="🚨",
        descricao="Denuncie um membro ou comportamento",
        pergunta="Quem ou o que você quer denunciar?",
        exemplo="Nome, ID ou link da mensagem, se souber",
        detalhes="O que aconteceu e onde?",
        dica="Conte o que aconteceu e, se lembrar, informe a data e o canal.",
        orientacao="╰ ↳ Envie as provas aqui. Não exponha a situação em canais públicos.",
    ),
    "pagamentos": Categoria(
        nome="Pagamentos",
        icone="💰",
        descricao="Problemas ou dúvidas sobre pagamentos",
        pergunta="Qual é o pedido ou produto?",
        exemplo="Número do pedido, se tiver, ou nome do produto",
        detalhes="Como podemos ajudar?",
        dica="Descreva a dúvida sem incluir dados pessoais ou bancários.",
        orientacao="╰ ↳ Se enviar comprovante, oculte CPF, chave Pix, QR Code e dados bancários.",
    ),
    "outros": Categoria(
        nome="Outros",
        icone="❓",
        descricao="Assuntos que não se encaixam nas opções acima",
        pergunta="Qual é o assunto?",
        exemplo="Resuma em poucas palavras",
        detalhes="Descreva o que você precisa",
        dica="Inclua os detalhes que vão ajudar a equipe a responder.",
        orientacao="╰ ↳ Pode complementar seu pedido com exemplos, links ou imagens neste canal.",
    ),
}
