"""Cartões, botões e formulários da Storeclub. Os botões continuam valendo depois de um deploy."""

import re

import discord

from ..equipe import CANAL_AVALIACOES_ID
from ..models import LojaCupom, LojaPedido, LojaProduto
from ..utils.componentes import COR_ROXY
from .banco import CONCLUIDO, Resumo, vencido
from .dinheiro import com_desconto, reais
from .equipe import CARGO_CHEFE_VENDAS_ID, CARGO_VENDEDOR_ID

ITEM = "<a:lucidanimed:1588288345748938935>"
TITULO = "<a:emoji_1432:1588288343521763451>"
VERDE, CINZA, AMARELO = (discord.Colour.from_str(cor) for cor in ("#52C878", "#8B8B96", "#FEE75C"))

# Limites dos menus do Discord: 25 opções, e uma delas é "Outro pedido".
MAX_CUPONS, MAX_PRODUTOS = 25, 24
OUTRO = "outro"

Estilo = discord.ButtonStyle
BOTOES = {
    # Vitrine. Estes textos mudam no topo de cogs/storeclub.py.
    "comprar": ("Comprar", "🛍️", Estilo.primary),
    "cupom": ("Cupom", "🎟️", Estilo.secondary),
    "produtos": ("Produtos", "📦", Estilo.secondary),
    # Pedido. O número é o do pedido.
    "assumir": ("Assumir", "✋", Estilo.primary),
    "confirmar": ("Confirmar compra", "✅", Estilo.success),
    "cancelar": ("Cancelar pedido", "✖️", Estilo.danger),
    "aplicar": ("Usar cupom", "🎟️", Estilo.secondary),
    "avaliar": ("Avaliar compra", "⭐", Estilo.primary),
    "apagar": ("Apagar canal", "🗑️", Estilo.danger),
    # Gestão.
    "novocupom": ("Adicionar cupom", "➕", Estilo.success),
    "tiracupom": ("Remover cupom", "🗑️", Estilo.danger),
    "divulgar": ("Divulgar cupom", "📣", Estilo.secondary),
    "novoproduto": ("Adicionar produto", "➕", Estilo.success),
    "tiraproduto": ("Remover produto", "🗑️", Estilo.danger),
}


class BotaoLoja(discord.ui.DynamicItem[discord.ui.Button], template=r"roxy:loja:(?P<acao>[a-z]+):(?P<id>\d+)"):
    def __init__(self, acao: str, id_: int = 0, *, rotulo: str = "", icone: str = "") -> None:
        self.acao, self.id_ = acao, id_
        padrao, emoji, estilo = BOTOES[acao]
        super().__init__(
            discord.ui.Button(label=rotulo or padrao, emoji=icone or emoji, style=estilo, custom_id=f"roxy:loja:{acao}:{id_}")
        )

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match):
        return cls(match["acao"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Storeclub").apertou(interaction, self.acao, self.id_)


def texto_seguro(texto: str, limite: int) -> str:
    """Texto de cliente sem Markdown quebrado. As menções já são barradas no envio."""
    return discord.utils.escape_markdown(" ".join(texto.split())[:limite])


def cartao(
    titulo: str, *textos: str, cor: discord.Colour = COR_ROXY, botoes: tuple = (), imagem_url: str | None = None,
    arquivo: str = "",
) -> discord.ui.LayoutView:
    """Mesmo desenho dos outros painéis: banner opcional, título e seções separadas por linhas."""
    caixa = discord.ui.Container(accent_color=cor)
    if imagem_url:
        caixa.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(imagem_url, description="Storeclub")))
    caixa.add_item(discord.ui.TextDisplay(f"## {titulo}"))
    for texto in filter(None, textos):
        caixa.add_item(discord.ui.Separator())
        caixa.add_item(discord.ui.TextDisplay(texto))
    if arquivo:
        caixa.add_item(discord.ui.File(f"attachment://{arquivo}"))
    for linha in botoes:
        caixa.add_item(discord.ui.ActionRow(*linha))
    return discord.ui.LayoutView(timeout=None).add_item(caixa)


# Pedido --------------------------------------------------------------------------
def _marca(pedido: LojaPedido) -> str:
    return " 🧪 TESTE" if pedido.teste else ""


def preco_do(pedido: LojaPedido) -> str:
    if pedido.preco is None:
        return "a combinar" + (f", com **{pedido.desconto}% de desconto**" if pedido.desconto else "")
    if not pedido.desconto:
        return f"**{reais(pedido.preco)}**"
    return f"~~{reais(pedido.preco)}~~ **{reais(com_desconto(pedido.preco, pedido.desconto))}**"


def cartao_pedido(
    pedido: LojaPedido, *, aviso: str = "", vantagem: str = "", chamar: bool = False, imagem_url: str | None = None
) -> discord.ui.LayoutView:
    linhas = [
        f"{ITEM} **Cliente:** <@{pedido.user_id}>",
        f"{ITEM} **Produto ou serviço:** {texto_seguro(pedido.produto, 120)}",
    ]
    if pedido.detalhes:
        linhas.append(f"{ITEM} **Detalhes:** {texto_seguro(pedido.detalhes, 600)}")
    linhas.append(f"{ITEM} **Valor:** {preco_do(pedido)}")
    if pedido.cupom:
        linhas.append(f"{ITEM} **Cupom:** `{pedido.cupom}` ({pedido.desconto}%)")
    if vantagem:
        linhas.append(f"{ITEM} **Vantagem do cliente:** {vantagem}\n-# Não entra sozinha no valor: a equipe aplica quando couber.")
    if pedido.vendedor_id:
        situacao = f"{ITEM} Atendimento com <@{pedido.vendedor_id}>."
    else:
        situacao = f"{ITEM} A equipe vai confirmar disponibilidade, valor e forma de pagamento neste canal."
    situacao += "\n-# Nunca mande senha, código ou dados de cartão aqui. A equipe não pede isso."
    botoes = [BotaoLoja("confirmar", pedido.id), BotaoLoja("cancelar", pedido.id)]
    if not pedido.cupom:
        botoes.append(BotaoLoja("aplicar", pedido.id))
    if not pedido.vendedor_id:
        botoes.insert(0, BotaoLoja("assumir", pedido.id))
    view = cartao(
        f"{TITULO} Pedido #{pedido.id}{_marca(pedido)}", "\n".join(linhas), aviso, situacao,
        cor=AMARELO if pedido.teste else COR_ROXY, botoes=(botoes,), imagem_url=imagem_url,
    )
    if chamar:
        view.add_item(discord.ui.TextDisplay(f"<@&{CARGO_VENDEDOR_ID}> <@&{CARGO_CHEFE_VENDAS_ID}> pedido novo de <@{pedido.user_id}>."))
    return view


def cartao_encerrado(pedido: LojaPedido, quem: str) -> discord.ui.LayoutView:
    """Substitui o cartão do pedido, já sem os botões de atendimento."""
    concluido = pedido.status == CONCLUIDO
    linhas = [f"{ITEM} **Cliente:** <@{pedido.user_id}>", f"{ITEM} **Produto ou serviço:** {texto_seguro(pedido.produto, 120)}"]
    if concluido:
        linhas.append(f"{ITEM} **Valor pago:** {reais(pedido.valor or 0)}")
    if pedido.cupom:
        destino = "usado nesta compra" if concluido and not pedido.teste else "liberado de novo"
        linhas.append(f"{ITEM} **Cupom:** `{pedido.cupom}`, {destino}")
    if concluido:
        fim = f"Obrigada pela compra! Conte como foi: sua avaliação aparece em <#{CANAL_AVALIACOES_ID}>."
        if pedido.teste:
            fim = "Era só um teste: nada entrou nas vendas. Pode avaliar também, que não sai no canal público."
    else:
        fim = "Mudou de ideia? É só abrir outro pedido."
    botoes = (BotaoLoja("avaliar", pedido.id),) if concluido and not pedido.nota else ()
    return cartao(
        f"{'✅ Compra confirmada' if concluido else '✖️ Pedido cancelado'} • #{pedido.id}{_marca(pedido)}",
        "\n".join(linhas), f"{quem}\n{fim}", cor=VERDE if concluido else CINZA,
        botoes=((*botoes, BotaoLoja("apagar", pedido.id)),),
    )


def cartao_registro(pedido: LojaPedido) -> discord.ui.LayoutView:
    concluido = pedido.status == CONCLUIDO
    linhas = [f"{ITEM} **Cliente:** <@{pedido.user_id}>", f"{ITEM} **Produto ou serviço:** {texto_seguro(pedido.produto, 120)}"]
    if concluido:
        linhas.append(f"{ITEM} **Valor pago:** {reais(pedido.valor or 0)}")
    if pedido.cupom:
        linhas.append(f"{ITEM} **Cupom:** `{pedido.cupom}` ({pedido.desconto}%)")
    if pedido.vendedor_id:
        linhas.append(f"{ITEM} **Vendedor:** <@{pedido.vendedor_id}>")
    titulo = "💰 Venda" if concluido else "✖️ Pedido cancelado"
    return cartao(
        f"{titulo} #{pedido.id}{_marca(pedido)}", "\n".join(linhas),
        f"-# Aberto <t:{pedido.criado_em}:f> • Encerrado <t:{pedido.encerrado_em or pedido.criado_em}:f>",
        cor=AMARELO if pedido.teste else VERDE if concluido else CINZA,
    )


def cartao_avaliacao(pedido: LojaPedido, nota: int, comentario: str) -> discord.ui.LayoutView:
    return cartao(
        f"{'⭐' * nota} Avaliação da Storeclub{_marca(pedido)}",
        f"{ITEM} **Cliente:** <@{pedido.user_id}>\n{ITEM} **Compra:** {texto_seguro(pedido.produto, 120)}",
        f"> {texto_seguro(comentario, 400)}" if comentario else "",
        cor=AMARELO if pedido.teste else VERDE,
    )


# Cupons e produtos ---------------------------------------------------------------
def lista_de_cupons(cupons: list[LojaCupom]) -> str:
    return "\n".join(
        f"{ITEM} **`{cupom.codigo}`**: **{cupom.desconto}%** de desconto"
        + (f", até <t:{cupom.vence_em}:d>" if cupom.vence_em else "")
        for cupom in cupons
    )


def lista_de_produtos(produtos: list[LojaProduto]) -> str:
    linhas = [
        f"{ITEM} **{texto_seguro(p.nome, 80)}**: {reais(p.preco) if p.preco is not None else 'valor a combinar'}" for p in produtos
    ]
    completa = "\n".join(
        linha + (f"\n-# {texto_seguro(p.descricao, 60)}" if p.descricao else "") for linha, p in zip(linhas, produtos, strict=True)
    )
    # Uma mensagem aceita 4.000 caracteres: com a lista cheia, saem as descrições.
    return completa if len(completa) <= 3600 else "\n".join(linhas)


def cartao_gestao(cupons: list[tuple[LojaCupom, int]], produtos: list[LojaProduto]) -> discord.ui.LayoutView:
    linhas = []
    for cupom, usos in cupons:
        partes = [f"**{cupom.desconto}%**", f"{usos}/{cupom.limite} usos" if cupom.limite else f"{usos} uso(s)"]
        if cupom.vence_em:
            partes.append("**vencido**" if vencido(cupom) else f"até <t:{cupom.vence_em}:d>")
        if not cupom.publico:
            partes.append("🔒 secreto")
        linhas.append(f"`{cupom.codigo}` " + " • ".join(partes))
    nomes = "\n".join(
        f"{texto_seguro(p.nome, 45)} • {reais(p.preco) if p.preco is not None else 'a combinar'}" for p in produtos
    )
    caixa = discord.ui.Container(accent_color=COR_ROXY)
    caixa.add_item(
        discord.ui.TextDisplay(
            f"## {TITULO} Gestão da Storeclub\n-# Só Sants, Queiroz e <@&{CARGO_CHEFE_VENDAS_ID}> conseguem usar estes botões."
        )
    )
    caixa.add_item(discord.ui.Separator())
    caixa.add_item(discord.ui.TextDisplay("**🎟️ Cupons**\n" + ("\n".join(linhas) or "Nenhum cupom ativo.")))
    botoes = [BotaoLoja("novocupom")]
    if cupons:
        botoes += [BotaoLoja("tiracupom"), BotaoLoja("divulgar")]
    caixa.add_item(discord.ui.ActionRow(*botoes))
    caixa.add_item(discord.ui.Separator())
    caixa.add_item(
        discord.ui.TextDisplay(
            "**📦 Produtos**\n" + (nomes or "Nenhum produto. Sem eles, o cliente escreve o que quer comprar.")
        )
    )
    botoes = [BotaoLoja("novoproduto")]
    if produtos:
        botoes.append(BotaoLoja("tiraproduto"))
    caixa.add_item(discord.ui.ActionRow(*botoes))
    caixa.add_item(discord.ui.TextDisplay("-# Para mudar um cupom ou produto, adicione de novo com o mesmo código ou nome."))
    return discord.ui.LayoutView(timeout=None).add_item(caixa)


def texto_resumo(resumo: Resumo) -> tuple[str, ...]:
    media = f"{sum(resumo.notas) / len(resumo.notas):.1f}".replace(".", ",") if resumo.notas else ""
    numeros = [
        f"{ITEM} **Vendas:** {resumo.vendas}",
        f"{ITEM} **Total:** {reais(resumo.total)}",
        f"{ITEM} **Ticket médio:** {reais(resumo.total // resumo.vendas) if resumo.vendas else '—'}",
        f"{ITEM} **Descontos dados:** {reais(resumo.descontos)}",
        f"{ITEM} **Cancelados:** {resumo.cancelados} • **Abertos agora:** {resumo.abertos}",
    ]
    if media:
        numeros.append(f"{ITEM} **Avaliação:** {media} de 5 ({len(resumo.notas)})")
    vendedores = sorted(resumo.vendedores.items(), key=lambda par: -sum(par[1]))[:10]
    equipe = "\n".join(f"<@{id_}>: {len(valores)} venda(s), {reais(sum(valores))}" for id_, valores in vendedores)
    return (
        "\n".join(numeros),
        f"**Por vendedor**\n{equipe}" if equipe else "",
        _ranking("Mais vendidos", resumo.produtos),
        _ranking("Cupons usados", resumo.cupons),
    )


def _ranking(titulo: str, contagem: dict[str, int]) -> str:
    itens = sorted(contagem.items(), key=lambda par: -par[1])[:5]
    return f"**{titulo}**\n" + "\n".join(f"{texto_seguro(nome, 80)}: {n}" for nome, n in itens) if itens else ""


# Formulários ---------------------------------------------------------------------
def _campo(rotulo: str, descricao: str = "", *, longo: bool = False, **opcoes) -> discord.ui.Label:
    estilo = discord.TextStyle.paragraph if longo else discord.TextStyle.short
    return discord.ui.Label(
        text=rotulo, description=descricao or None, component=discord.ui.TextInput(style=estilo, **opcoes)
    )


def _escolha(rotulo: str, descricao: str, opcoes: list[discord.SelectOption]) -> discord.ui.Label:
    return discord.ui.Label(text=rotulo, description=descricao or None, component=discord.ui.Select(options=opcoes))


class FormularioCompra(discord.ui.Modal):
    def __init__(self, cog, titulo: str, produtos: list[LojaProduto]) -> None:
        super().__init__(title=titulo)
        self.cog, self.produto = cog, None
        if produtos:
            opcoes = [
                discord.SelectOption(
                    label=p.nome, value=str(p.id), description=reais(p.preco) if p.preco is not None else "Valor a combinar"
                )
                for p in produtos[:MAX_PRODUTOS]
            ]
            opcoes.append(discord.SelectOption(label="Outro pedido", value=OUTRO, description="Explique no campo abaixo"))
            self.produto = _escolha("Produto", "", opcoes)
            self.add_item(self.produto)
        self.detalhes = _campo(
            "Detalhes" if produtos else "Produto ou serviço",
            "Cor, nome, quantidade… o que a equipe precisa saber." if produtos else "Escreva o que deseja comprar; a equipe confirma os detalhes.",
            longo=True, placeholder="Ex.: cargo personalizado", required=not produtos, min_length=None if produtos else 3, max_length=600,
        )
        self.cupom = _campo("Cupom (opcional)", "Cada cupom vale uma vez por pessoa.", required=False, max_length=32)
        self.add_item(self.detalhes)
        self.add_item(self.cupom)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.criar_pedido(
            interaction,
            escolha=self.produto.component.values[0] if self.produto else OUTRO,
            detalhes=self.detalhes.component.value.strip(),
            cupom=self.cupom.component.value,
        )


class FormularioUsarCupom(discord.ui.Modal):
    def __init__(self, cog, id_: int) -> None:
        super().__init__(title="Usar cupom")
        self.cog, self.id_ = cog, id_
        self.codigo = _campo("Código", "Cada cupom vale uma vez por pessoa.", max_length=32)
        self.add_item(self.codigo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.aplicar_cupom(interaction, self.id_, self.codigo.component.value)


class FormularioConfirmar(discord.ui.Modal):
    def __init__(self, cog, pedido: LojaPedido) -> None:
        super().__init__(title=f"Confirmar compra #{pedido.id}")
        self.cog, self.id_ = cog, pedido.id
        calculado = com_desconto(pedido.preco, pedido.desconto) if pedido.preco is not None else None
        dica = "Confirme só depois de conferir o pagamento."
        if pedido.desconto:
            dica += f" Já com os {pedido.desconto}% do cupom." if calculado is not None else f" Aplique os {pedido.desconto}% do cupom."
        self.valor = _campo(
            "Valor pago", dica, max_length=15, placeholder="Ex.: 25,00",
            default=reais(calculado).removeprefix("R$ ") if calculado is not None else None,
        )
        self.add_item(self.valor)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.confirmar(interaction, self.id_, self.valor.component.value)


class FormularioAvaliar(discord.ui.Modal):
    def __init__(self, cog, id_: int) -> None:
        super().__init__(title="Avaliar compra")
        self.cog, self.id_ = cog, id_
        nomes = ("Ruim", "Regular", "Boa", "Muito boa", "Excelente")
        opcoes = [discord.SelectOption(label=f"{'⭐' * n} {nomes[n - 1]}", value=str(n)) for n in range(5, 0, -1)]
        self.nota = _escolha("Nota", "", opcoes)
        self.comentario = _campo("Comentário (opcional)", "Aparece para todos, com o seu nome.", longo=True, required=False, max_length=400)
        self.add_item(self.nota)
        self.add_item(self.comentario)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.avaliar(interaction, self.id_, int(self.nota.component.values[0]), self.comentario.component.value.strip())


class FormularioCupom(discord.ui.Modal):
    def __init__(self, cog) -> None:
        super().__init__(title="Adicionar cupom")
        self.cog = cog
        self.codigo = _campo("Código", "De 3 a 20 letras e números, sem espaço.", placeholder="Ex.: VERAO10", min_length=3, max_length=20)
        self.desconto = _campo("Desconto (%)", placeholder="Ex.: 10", max_length=4)
        self.limite = _campo("Limite de usos no total", "Vazio = sem limite. Por pessoa, é sempre uma vez.", required=False, max_length=5)
        self.dias = _campo("Validade em dias", "Vazio = não vence.", required=False, max_length=3)
        self.publico = _escolha(
            "Quem fica sabendo", "",
            [
                discord.SelectOption(label="Todos", value="sim", description="Aparece no botão Cupom da loja", default=True),
                discord.SelectOption(label="Secreto", value="nao", description="Só funciona para quem recebeu o código"),
            ],
        )
        for campo in (self.codigo, self.desconto, self.limite, self.dias, self.publico):
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.salvar_cupom(
            interaction, self.codigo.component.value, self.desconto.component.value, self.limite.component.value,
            self.dias.component.value, self.publico.component.values[0] == "sim",
        )


class FormularioProduto(discord.ui.Modal):
    def __init__(self, cog) -> None:
        super().__init__(title="Adicionar produto")
        self.cog = cog
        self.nome = _campo("Nome", placeholder="Ex.: Cargo personalizado", min_length=2, max_length=80)
        self.preco = _campo("Preço", "Vazio = valor a combinar.", placeholder="Ex.: 25,00", required=False, max_length=15)
        self.descricao = _campo("Descrição curta", required=False, max_length=60)
        for campo in (self.nome, self.preco, self.descricao):
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.salvar_produto(
            interaction, self.nome.component.value, self.preco.component.value, self.descricao.component.value.strip()
        )


class FormularioEscolher(discord.ui.Modal):
    """Um menu só: remover cupom, divulgar cupom ou remover produto."""

    def __init__(self, cog, acao: str, aviso: str, opcoes: list[discord.SelectOption]) -> None:
        super().__init__(title=BOTOES[acao][0])
        self.cog, self.acao = cog, acao
        self.escolha = _escolha("Qual?", aviso, opcoes)
        self.add_item(self.escolha)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.escolheu(interaction, self.acao, self.escolha.component.values[0])


