"""Cartões e botões da moderação. Os botões continuam valendo depois de um deploy."""

import re

import discord

from ..models import ModCaso
from ..utils.componentes import COR_ROXY
from .casos import APLICADO, FALHOU, MEDIDAS, PENDENTE, RECUSADO, duracao

VERDE = discord.Colour.from_str("#57F287")
VERMELHO = discord.Colour.from_str("#ED4245")
CINZA = discord.Colour.from_str("#80848E")

Estilo = discord.ButtonStyle
BOTOES = {
    "confirmar": ("Confirmar", "✅", Estilo.success),
    "recusar": ("Recusar", "✖️", Estilo.secondary),
    "castigar": ("Castigar 1 h", "🔇", Estilo.primary),
    "banir": ("Banir", "🔨", Estilo.danger),
    "engano": ("Foi engano", "🕊️", Estilo.secondary),
    "pausar": ("Pausar convites por 1 h", "⛔", Estilo.danger),
    "retomar": ("Liberar convites", "✅", Estilo.success),
}


class BotaoModeracao(
    discord.ui.DynamicItem[discord.ui.Button], template=r"roxy:mod:(?P<acao>[a-z]+):(?P<alvo>\d+)"
):
    """`alvo` é o número do caso, o ID da pessoa ou zero, conforme a ação."""

    def __init__(self, acao: str, alvo: int = 0) -> None:
        self.acao, self.alvo = acao, alvo
        rotulo, icone, estilo = BOTOES[acao]
        super().__init__(
            discord.ui.Button(label=rotulo, emoji=icone, style=estilo, custom_id=f"roxy:mod:{acao}:{alvo}")
        )

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match):
        return cls(match["acao"], int(match["alvo"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Moderacao").apertou(interaction, self.acao, self.alvo)


def montar(
    titulo: str, texto: str, *, cor: discord.Colour = COR_ROXY, botoes: tuple[BotaoModeracao, ...] = ()
) -> discord.ui.LayoutView:
    cartao = discord.ui.Container(discord.ui.TextDisplay(f"## {titulo}"), discord.ui.TextDisplay(texto), accent_color=cor)
    if botoes:
        cartao.add_item(discord.ui.Separator())
        cartao.add_item(discord.ui.ActionRow(*botoes))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def cartao_caso(caso: ModCaso, *, detalhe: str = "") -> discord.ui.LayoutView:
    """O pedido enquanto espera e o resultado depois da decisão."""
    medida = MEDIDAS[caso.medida]
    linhas = [f"**Quem:** <@{caso.user_id}> (`{caso.nome}`, `{caso.user_id}`)", f"**Motivo:** {caso.motivo}"]
    if caso.medida == "castigar":
        linhas.append(f"**Duração:** {duracao(caso.minutos)}")
    linhas.append(f"**Pedido por:** <@{caso.pedido_por}>")
    if caso.situacao == PENDENTE:
        linhas.append("-# Só Sants ou Queiroz podem confirmar. O pedido vale por 7 dias.")
        botoes = (BotaoModeracao("confirmar", caso.id), BotaoModeracao("recusar", caso.id))
        return montar(f"{medida.icone} Pedido #{caso.id}: {medida.nome}", "\n".join(linhas), botoes=botoes)
    cor, fim = {
        APLICADO: (VERDE, "✅ Aplicado"),
        RECUSADO: (CINZA, "✖️ Recusado"),
        FALHOU: (VERMELHO, "⚠️ Não deu certo"),
    }[caso.situacao]
    linhas.append(f"**{fim}** por <@{caso.decidido_por}>")
    if detalhe:
        linhas.append(f"-# {detalhe}")
    return montar(f"{medida.icone} Caso #{caso.id}: {medida.nome}", "\n".join(linhas), cor=cor)
