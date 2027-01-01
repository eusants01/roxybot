"""Cartões, botões e formulários das parcerias. Os botões continuam valendo depois de um deploy."""

import re

import discord

from ..equipe import CHEFES
from ..models import Divulgacao, Parceria
from ..moderacao.cartoes import CINZA, VERDE, VERMELHO
from ..utils.componentes import COR_ROXY
from .propostas import APROVADA, CAMPOS, ENCERRADA, EQUIPE, ETAPAS, RECUSADA, TRIAGEM, dados_de, faltando

# Os mesmos emojis dos painéis.
EMOJI_TITULO = "<a:emoji_1432:1588288343521763451>"
EMOJI_ITEM = "<a:lucidanimed:1588288345748938935>"

Estilo = discord.ButtonStyle
BOTOES = {
    "abrir": ("Solicitar parceria", "🤝", Estilo.primary),
    "chamar": ("Falar com a equipe", "🙋", Estilo.secondary),
    "encerrar": ("Encerrar", "🔒", Estilo.danger),
    "assumir": ("Assumir", "✋", Estilo.primary),
    "aprovar": ("Aprovar", "✅", Estilo.success),
    "recusar": ("Recusar", "✖️", Estilo.danger),
    "apagar": ("Apagar canal", "🗑️", Estilo.danger),
    # Nestes dois, o número é o da versão da divulgação, e não o da parceria.
    "publicar": ("Publicar", "📣", Estilo.success),
    "devolver": ("Pedir ajuste", "✏️", Estilo.secondary),
}
CORES = {TRIAGEM: COR_ROXY, EQUIPE: discord.Colour.from_str("#FEE75C"), APROVADA: VERDE, RECUSADA: VERMELHO, ENCERRADA: CINZA}


class BotaoParceria(
    discord.ui.DynamicItem[discord.ui.Button], template=r"roxy:parceria:(?P<acao>[a-z]+):(?P<id>\d+)"
):
    def __init__(self, acao: str, id_: int = 0, *, rotulo: str = "", icone: str = "") -> None:
        self.acao, self.id_ = acao, id_
        padrao, emoji, estilo = BOTOES[acao]
        super().__init__(
            discord.ui.Button(
                label=rotulo or padrao, emoji=icone or emoji, style=estilo, custom_id=f"roxy:parceria:{acao}:{id_}"
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match):
        return cls(match["acao"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Parcerias").apertou(interaction, self.acao, self.id_)


def texto_seguro(texto: str, limite: int) -> str:
    """Texto de visitante sem Markdown quebrado. As menções já são barradas no envio."""
    return discord.utils.escape_markdown(" ".join(texto.split())[:limite])


def _cartao(
    titulo: str, *textos: str, cor: discord.Colour, botoes: tuple = (), imagem_url: str | None = None
) -> discord.ui.LayoutView:
    """Mesmo desenho dos painéis: banner opcional, título e seções separadas por linhas."""
    cartao = discord.ui.Container(accent_color=cor)
    if imagem_url:
        cartao.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(imagem_url)))
    cartao.add_item(discord.ui.TextDisplay(f"## {titulo}"))
    for texto in filter(None, textos):
        cartao.add_item(discord.ui.Separator())
        cartao.add_item(discord.ui.TextDisplay(texto))
    if botoes:
        cartao.add_item(discord.ui.Separator())
        cartao.add_item(discord.ui.ActionRow(*botoes))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def cartao_ticket(parceria: Parceria, imagem_url: str | None = None) -> discord.ui.LayoutView:
    """Abre o ticket. É visto por quem pediu: nada de avaliação interna aqui."""
    dados = dados_de(parceria)
    return _cartao(
        f"{EMOJI_TITULO} Proposta __recebida__\n-# É só conversar por aqui: a Roxy tira dúvidas e a equipe decide.",
        f"<@{parceria.user_id}>\n"
        f" {EMOJI_ITEM} Comunidade: **{texto_seguro(dados['comunidade'], 100)}**\n"
        f" {EMOJI_ITEM} Porte: **{texto_seguro(dados.get('porte') or 'não informado', 60)}**",
        f"**Proposta**\n> {texto_seguro(dados['proposta'], 900)}",
        "-# A Roxy é uma IA: suas mensagens aqui são processadas por ela e lidas pela equipe. Não envie dados pessoais.",
        cor=COR_ROXY,
        imagem_url=imagem_url,
        botoes=(BotaoParceria("chamar", parceria.id), BotaoParceria("encerrar", parceria.id)),
    )


def cartao_equipe(parceria: Parceria, anteriores: list[Parceria], divulgacao: str = "") -> discord.ui.LayoutView:
    """Acompanha a proposta no canal de solicitações, do começo ao fim. Os cortes somam menos de 4.000 caracteres."""
    dados = dados_de(parceria)
    limites = {"proposta": 500, "observacao": 250}
    linhas = [f"**Quem:** <@{parceria.user_id}> • **Ticket:** <#{parceria.channel_id}>", f"**Etapa:** {ETAPAS[parceria.etapa]}"]
    if parceria.assumida_por:
        linhas.append(f"**Atendendo:** <@{parceria.assumida_por}>")
    if parceria.decidida_por:
        linhas.append(f"**Decisão:** <@{parceria.decidida_por}>")
    if divulgacao:
        linhas.append(f"**Divulgação:** {divulgacao}")
    for campo, nome in CAMPOS.items():
        if dados.get(campo):
            # O link fica sem clique: pode ser golpe.
            valor = f"`{dados[campo][:150].replace('`', '')}`" if campo == "link" else texto_seguro(dados[campo], limites.get(campo, 180))
            linhas.append(f"**{nome}:** {valor}")
    if parceria.etapa == TRIAGEM and (falta := faltando(dados)):
        linhas.append("-# A Roxy ainda está perguntando: " + ", ".join(CAMPOS[campo].lower() for campo in falta))
    historico = "\n".join(
        f"- #{antiga.id}, <t:{antiga.criado_em}:d>: {ETAPAS[antiga.etapa]}" for antiga in anteriores
    )
    botoes = ()
    if parceria.aberta:
        acoes = [] if parceria.assumida_por else ["assumir"]
        acoes += [] if parceria.etapa == APROVADA else ["aprovar", "recusar"]
        botoes = tuple(BotaoParceria(acao, parceria.id) for acao in [*acoes, "encerrar"])
    return _cartao(
        f"🤝 Parceria #{parceria.id}",
        "\n".join(linhas)[:1650],
        ("**Conferência do convite**\n" + parceria.verificacao)[:450] if parceria.verificacao else "",
        parceria.dossie[:1350],
        "**Propostas anteriores**\n" + historico if historico else "",
        cor=CORES[parceria.etapa],
        botoes=botoes,
    )


def cartao_parceiro(parceria: Parceria, divulgacao: Divulgacao, imagem_url: str | None) -> discord.ui.LayoutView:
    """A divulgação no canal de parceiros, com o texto como a pessoa escreveu."""
    botao = ()
    if divulgacao.link:
        rotulo = "Entrar no servidor" if "discord.gg/" in divulgacao.link else "Conhecer"
        botao = (discord.ui.Button(style=Estilo.link, label=rotulo, url=divulgacao.link),)
    return _cartao(
        f"{EMOJI_TITULO} {texto_seguro(dados_de(parceria)['comunidade'], 80)}\n"
        f"-# Parceiro do Connect Club • Representante: <@{parceria.user_id}>",
        divulgacao.texto,
        cor=COR_ROXY,
        imagem_url=imagem_url,
        botoes=botao,
    )


def cartao_conferir(
    parceria: Parceria, divulgacao: Divulgacao, alertas: list[str], imagem_url: str | None
) -> discord.ui.LayoutView:
    """Prévia para a equipe. Com algum alerta, o texto vai em bloco, para nenhum link suspeito ficar clicável."""
    texto = divulgacao.texto
    if alertas:
        texto = f"```\n{texto.replace('```', '')}\n```"
        parecer = "\n".join(f"⚠️ {alerta}" for alerta in alertas)[:600]
    else:
        parecer = "✅ Li tudo e não achei problema. O convite funciona e é do servidor aprovado."
        if "discord.gg/" not in divulgacao.link:
            parecer = "✅ Li tudo e não achei problema."
    return _cartao(
        f"{EMOJI_TITULO} Divulgação da __parceria #{parceria.id}__\n"
        f"-# {texto_seguro(dados_de(parceria)['comunidade'], 60)} • Ticket: <#{parceria.channel_id}>",
        f"{parecer}\n-# {' '.join(f'<@{id_}>' for id_ in CHEFES)}, publicar ou pedir ajuste?",
        texto,
        cor=CORES[EQUIPE] if alertas else COR_ROXY,
        imagem_url=imagem_url,
        botoes=(BotaoParceria("publicar", divulgacao.id), BotaoParceria("devolver", divulgacao.id)),
    )


def cartao_encerrado(parceria: Parceria, motivo: str) -> discord.ui.LayoutView:
    return _cartao(
        "🔒 Atendimento encerrado",
        f"{motivo}\n-# Para uma nova proposta, use o painel de parcerias.",
        cor=CINZA,
        botoes=(BotaoParceria("apagar", parceria.id),),
    )


class FormularioParceria(discord.ui.Modal):
    def __init__(self, cog) -> None:
        super().__init__(title="Proposta de parceria")
        self.cog = cog
        self.campos = {
            "comunidade": discord.ui.Label(
                text="Nome da comunidade",
                description="Servidor, grupo ou projeto que está propondo a parceria.",
                component=discord.ui.TextInput(placeholder="Ex.: Comunidade Exemplo", max_length=80),
            ),
            "link": discord.ui.Label(
                text="Convite do servidor ou rede social",
                description="De preferência, um convite do Discord que não expire.",
                component=discord.ui.TextInput(placeholder="https://discord.gg/...", max_length=200),
            ),
            "porte": discord.ui.Label(
                text="Porte aproximado",
                description="Quantidade aproximada de membros ou alcance.",
                component=discord.ui.TextInput(placeholder="Ex.: cerca de 500 membros", required=False, max_length=60),
            ),
            "proposta": discord.ui.Label(
                text="Como a parceria funcionaria?",
                description="O que cada lado oferece e o que vocês esperam.",
                component=discord.ui.TextInput(
                    style=discord.TextStyle.paragraph,
                    placeholder="Explique a ideia, a divulgação e os projetos em conjunto...",
                    min_length=20,
                    max_length=900,
                ),
            ),
        }
        for campo in self.campos.values():
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        dados = {nome: campo.component.value.strip() for nome, campo in self.campos.items()}
        await self.cog.abrir_ticket(interaction, {nome: valor for nome, valor in dados.items() if valor})


class FormularioDecisao(discord.ui.Modal):
    """Recado que acompanha a decisão e vai para o ticket."""

    def __init__(self, cog, id_: int, aprovar: bool) -> None:
        super().__init__(title=f"{'Aprovar' if aprovar else 'Recusar'} parceria #{id_}")
        self.cog, self.id_, self.aprovar = cog, id_, aprovar
        self.recado = discord.ui.Label(
            text="Próximos passos" if aprovar else "Motivo",
            description="Quem pediu a parceria vai ler isto.",
            component=discord.ui.TextInput(
                style=discord.TextStyle.paragraph,
                placeholder="Ex.: mande o texto de divulgação aqui." if aprovar else "Ex.: no momento buscamos outro perfil.",
                required=not aprovar,
                max_length=600,
            ),
        )
        self.add_item(self.recado)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.decidir(interaction, self.id_, self.aprovar, self.recado.component.value.strip())


class FormularioAjuste(discord.ui.Modal):
    """O que o parceiro precisa mudar no texto ou no banner."""

    def __init__(self, cog, id_: int) -> None:
        super().__init__(title="Pedir ajuste na divulgação")
        self.cog, self.id_ = cog, id_
        self.recado = discord.ui.Label(
            text="O que precisa mudar?",
            description="Quem pediu a parceria vai ler isto.",
            component=discord.ui.TextInput(
                style=discord.TextStyle.paragraph, placeholder="Ex.: mande um banner sem propaganda de aposta.", max_length=600
            ),
        )
        self.add_item(self.recado)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.devolver_divulgacao(interaction, self.id_, self.recado.component.value.strip())
