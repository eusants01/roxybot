"""Mensagens V2, controles persistentes e formulários da Central de Suporte."""

from datetime import datetime

import discord

from ..models import Atendimento
from ..textos import MARCADOR, Campo, Mensagem
from ..utils.componentes import COR_ROXY
from ..utils.envio import PASTA_BANNERS
from ..utils.transcricao import FUSO
from . import mensagens as m

BANNER_PAINEL = PASTA_BANNERS / "suporte_painel.png"
BANNER_TICKET = PASTA_BANNERS / "suporte_ticket.png"
ID_MENU = "roxy:suporte:categoria"
TAMANHO_CURTO, TAMANHO_LONGO = 100, 700


def protocolo(ticket: Atendimento) -> str:
    data = datetime.fromtimestamp(ticket.criado_em, FUSO)
    return f"ROXY-{data:%y%m}-{ticket.id:04d}"


def seguro(texto: str) -> str:
    """Mantém a estrutura do cartão mesmo quando o usuário cola Markdown ou menções."""
    return discord.utils.escape_markdown(" ".join(texto.split()), ignore_links=False).replace("@", "@\u200b")


def tamanho(texto: str) -> int:
    return len(texto.encode("utf-16-le")) // 2


def blocos(textos: dict[str, str], valores: dict[str, str]) -> list[str]:
    """Troca os marcadores de uma vez só: a resposta de alguém com chaves nunca vira outro marcador."""
    partes = [MARCADOR.sub(lambda achado: valores.get(achado[1], achado[0]), texto) for texto in textos.values() if texto.strip()]
    if sum(tamanho(parte) for parte in partes) > 3950:
        raise ValueError("O cartão ficou longo demais. Encurte o texto.")
    return partes


def dados_painel(servidor: str) -> dict[str, str]:
    linhas = (
        m.PAINEL_LINHA.replace("{icone}", c.icone).replace("{nome}", c.nome).replace("{descricao}", c.descricao)
        for c in m.CATEGORIAS.values()
    )
    return {"servidor": seguro(servidor), "categorias": "\n".join(linhas)}


def validar_painel(textos: dict[str, str]) -> None:
    blocos(textos, dados_painel("S" * 200))


def validar_ticket(textos: dict[str, str]) -> None:
    junto = "".join(textos.values())
    for campo in ("usuario", "protocolo", "responsavel", "etapa", "respostas"):
        if "{" + campo + "}" not in junto:
            raise ValueError(f"Mantenha `{{{campo}}}` em algum lugar do ticket: a equipe precisa dessa informação.")
    # Reserva espaço para as respostas mesmo com todos os caracteres escapados.
    blocos(
        textos,
        {
            "servidor": "s" * 200,
            "categoria": "c" * 24,
            "icone": "💬",
            "usuario": "u" * 24,
            "protocolo": "p" * 24,
            "responsavel": "r" * 24,
            "etapa": "e" * 40,
            "equipe": "e" * 155,
            "orientacao": "o" * 125,
            "respostas": "r" * (2 * (TAMANHO_CURTO + TAMANHO_LONGO) + 115),
        },
    )


PAINEL = Mensagem(
    chave="suporte_painel",
    nome="Suporte: painel",
    icone="🎧",
    descricao="O painel público da Central de Suporte",
    marcadores=("servidor", "categorias"),
    validar=validar_painel,
    campos={
        "titulo": Campo("Título e apresentação", m.PAINEL_TITULO, "{servidor} vira o nome do servidor.", obrigatorio=True),
        "assuntos": Campo("Assuntos", m.PAINEL_ASSUNTOS, "{categorias} vira a lista de assuntos."),
        "como": Campo("Como funciona", m.PAINEL_COMO),
        "aviso": Campo("Aviso do rodapé", m.PAINEL_AVISO, maximo=500),
    },
)
TICKET = Mensagem(
    chave="suporte_ticket",
    nome="Suporte: ticket",
    icone="🎫",
    descricao="O cartão dentro de cada atendimento",
    marcadores=(
        "servidor", "icone", "categoria", "usuario", "protocolo", "responsavel", "etapa", "equipe", "orientacao", "respostas",
    ),
    validar=validar_ticket,
    campos={
        "titulo": Campo("Título", m.TICKET_TITULO, "Usa {icone}, {categoria} e {servidor}.", obrigatorio=True, maximo=300),
        "acompanhamento": Campo(
            "Acompanhamento", m.TICKET_ACOMPANHAMENTO, "Mantenha {protocolo}, {usuario}, {responsavel} e {etapa}.", obrigatorio=True
        ),
        "recado": Campo("Recado para a pessoa", m.TICKET_RECADO, "{orientacao} é a dica de cada assunto."),
        "respostas": Campo("Respostas do formulário", m.TICKET_RESPOSTAS, "Mantenha {respostas}.", obrigatorio=True, maximo=500),
    },
)


def _montar(arquivo, descricao: str, textos: list[str], linha, *, cor=COR_ROXY) -> discord.ui.LayoutView:
    caixa = discord.ui.Container(accent_color=cor)
    if arquivo.is_file():
        item = discord.MediaGalleryItem(f"attachment://{arquivo.name}", description=descricao)
        caixa.add_item(discord.ui.MediaGallery(item))
    for indice, bloco in enumerate(textos):
        if indice:
            caixa.add_item(discord.ui.Separator())
        caixa.add_item(discord.ui.TextDisplay(bloco))
    caixa.add_item(discord.ui.Separator())
    caixa.add_item(linha)
    return discord.ui.LayoutView(timeout=None).add_item(caixa)


class MenuCategoria(discord.ui.DynamicItem[discord.ui.Select], template=ID_MENU):
    def __init__(self, item=None):
        super().__init__(
            item
            if item is not None
            else discord.ui.Select(
                custom_id=ID_MENU,
                placeholder=m.MENU,
                min_values=1,
                max_values=1,
                options=[
                    discord.SelectOption(label=c.nome, emoji=c.icone, description=c.descricao, value=chave)
                    for chave, c in m.CATEGORIAS.items()
                ],
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item)

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Suporte").escolher(interaction, self.item.values[0])


class BotaoSuporte(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"roxy:suporte:(?P<acao>assumir|chamar|fechar|gerenciar):(?P<numero>\d+)",
):
    def __init__(self, acao: str, numero: int):
        self.acao, self.numero = acao, numero
        estilo = {
            "assumir": discord.ButtonStyle.success,
            "chamar": discord.ButtonStyle.secondary,
            "fechar": discord.ButtonStyle.danger,
            "gerenciar": discord.ButtonStyle.primary,
        }[acao]
        nome, emoji = m.BOTOES[acao]
        super().__init__(
            discord.ui.Button(
                label=nome,
                emoji=emoji,
                style=estilo,
                custom_id=f"roxy:suporte:{acao}:{numero}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["acao"], int(match["numero"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.client.get_cog("Suporte").acao(interaction, self.acao, self.numero)


def painel(servidor: str, textos: dict[str, str] | None = None) -> discord.ui.LayoutView:
    return _montar(
        BANNER_PAINEL,
        "Linha Direta • Central de Suporte",
        blocos(textos or PAINEL.originais, dados_painel(servidor)),
        discord.ui.ActionRow(MenuCategoria()),
    )


def acompanhamento(servidor: str, ticket: Atendimento, equipe: str, textos: dict[str, str] | None = None) -> discord.ui.LayoutView:
    categoria = m.CATEGORIAS[ticket.categoria]
    respostas = "\n".join(
        f"> **{seguro(pergunta)}**\n> {seguro(valor)}" for pergunta, valor in ticket.respostas.items()
    )
    dados = {
        "servidor": seguro(servidor),
        "icone": categoria.icone,
        "categoria": categoria.nome.upper(),
        "usuario": f"<@{ticket.usuario_id}>",
        "protocolo": protocolo(ticket),
        "etapa": m.ETAPAS[ticket.etapa],
        "responsavel": f"<@{ticket.responsavel_id}>" if ticket.responsavel_id else m.SEM_RESPONSAVEL,
        "orientacao": categoria.orientacao,
        "respostas": respostas,
        "equipe": equipe,
    }
    linha = discord.ui.ActionRow(*(BotaoSuporte(acao, ticket.id) for acao in m.BOTOES))
    cor = {"fila": COR_ROXY, "atendendo": discord.Colour(0x32D5A0), "aguardando": discord.Colour(0xFCBF54)}
    return _montar(
        BANNER_TICKET,
        "Sinal Noturno • Atendimento privado",
        blocos(textos or TICKET.originais, dados),
        linha,
        cor=cor[ticket.etapa],
    )


def campo(nome: str, dica: str, limite: int, *, longo=False):
    entrada = discord.ui.TextInput(
        style=discord.TextStyle.paragraph if longo else discord.TextStyle.short,
        max_length=limite,
        placeholder=dica,
    )
    return discord.ui.Label(text=nome, component=entrada)


class Pedido(discord.ui.Modal):
    def __init__(self, cog, categoria: str, painel_id: int):
        op = m.CATEGORIAS[categoria]
        super().__init__(title=f"{op.nome} • Connect Club", timeout=600)
        self.cog, self.categoria, self.painel_id = cog, categoria, painel_id
        self.curto = campo(op.pergunta, op.exemplo, TAMANHO_CURTO)
        self.longo = campo(op.detalhes, op.dica, TAMANHO_LONGO, longo=True)
        self.add_item(self.curto)
        self.add_item(self.longo)

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.abrir(
            interaction,
            self.categoria,
            self.painel_id,
            self.curto.component.value.strip(),
            self.longo.component.value.strip(),
        )


def atalhos(cog, numero: int, acoes: tuple, texto: str, *, timeout=120) -> discord.ui.LayoutView:
    """Controles auxiliares com validade curta. A permissão é revista em cada clique."""
    view = discord.ui.LayoutView(timeout=timeout).add_item(discord.ui.TextDisplay(texto))
    for indice, (chave, rotulo, emoji, cor) in enumerate(acoes):
        if indice % 3 == 0:
            linha = discord.ui.ActionRow()
            view.add_item(linha)
        botao = discord.ui.Button(label=rotulo, emoji=emoji, style=cor)

        async def executar(interaction, acao=chave):
            if acao == "cancelar":
                await interaction.response.edit_message(
                    view=discord.ui.LayoutView(timeout=30).add_item(
                        discord.ui.TextDisplay("O ticket continua aberto.")
                    )
                )
            elif acao in ("painel", "ticket", "equipe"):
                await cog.configurar(interaction, acao)
            else:
                await cog.acao(interaction, acao, numero)

        botao.callback = executar
        linha.add_item(botao)
    return view


def ajustes(cog) -> discord.ui.LayoutView:
    texto = (
        "### ✦ Ajustes da Central de Suporte\n"
        "Edite os textos ou escolha até cinco cargos para os próximos tickets.\n"
        "-# Os botões expiram em 10 minutos. Para as outras mensagens da Roxy, use `!editar`."
    )
    return atalhos(
        cog,
        0,
        (
            ("painel", "Editar painel", "✏️", discord.ButtonStyle.primary),
            ("ticket", "Editar ticket", "🎫", discord.ButtonStyle.primary),
            ("equipe", "Definir equipe", "🛡️", discord.ButtonStyle.secondary),
        ),
        texto,
        timeout=600,
    )


class SeletorEquipe(discord.ui.RoleSelect):
    def __init__(self, cog, cargos):
        super().__init__(
            placeholder="Selecione a equipe ou limpe para restaurar",
            min_values=0,
            max_values=5,
            default_values=cargos,
        )
        self.cog = cog

    async def callback(self, interaction):
        await self.cog.salvar_cargos(interaction, self.values)
