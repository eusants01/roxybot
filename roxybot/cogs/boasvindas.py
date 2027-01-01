"""Boas-vindas: textos, banner e evento de entrada."""

import time

import discord
from discord.ext import commands

from ..database import Database
from ..utils.envio import PASTA_BANNERS, enviar_cartao

# Canal padrão. O comando !configurar-boasvindas tem prioridade sobre ele.
CANAL_ID = 1400513168673079388
CANAL_REGRAS_ID = 15697435715135160420
CANAL_BOOSTERS_ID = 1588280258669445274

# Placeholders: {user}, {user_name}, {server}, {member_count}
TITULO = "<a:lucid_007:1588010275804684328> Boas-vindas ao Connect Club!"

MENSAGEM = """\
Oi, {user}! Eu sou a **Roxy**. <a:emoji_1432:1588288343521763451>

Dá uma olhada nas **regras** e vem se apresentar no chat. \
Pra quebrar o gelo, *o que você anda jogando?*"""

DESTAQUES = (
    (CANAL_REGRAS_ID, "<a:lucidanimed:1588288345748938935>", "Regras", "-# Leia as regras do servidor."),
    (CANAL_BOOSTERS_ID, "<a:lucidanimed:1588288345748938935>", "Boosters", "-# Confira as oportunidades para boosters."),
)

BANNER = PASTA_BANNERS / "boasvindas.png"


def criar_destaques(servidor: discord.Guild) -> list[discord.ui.Section]:
    """Cada chamada cria componentes novos e só inclui canais deste servidor."""
    secoes = []
    for canal_id, icone, botao, descricao in DESTAQUES:
        canal = servidor.get_channel(canal_id)
        if canal is None:
            continue
        secoes.append(
            discord.ui.Section(
                f"{icone} {canal.mention}\n{descricao}",
                accessory=discord.ui.Button(
                    style=discord.ButtonStyle.link, label=botao, url=canal.jump_url
                ),
            )
        )
    return secoes


class BoasVindas(commands.Cog):
    """Registra a entrada e envia as boas-vindas da Roxy."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._pausada_ate = 0.0

    def pausar(self, segundos: float) -> None:
        """Usado pela proteção durante um raid. As entradas continuam registradas."""
        self._pausada_ate = time.monotonic() + segundos

    @commands.Cog.listener()
    async def on_member_join(self, membro: discord.Member) -> None:
        await self.database.record_event(
            guild_id=membro.guild.id,
            member_id=membro.id,
            event_type="join",
            display_name=membro.display_name,
        )
        if time.monotonic() >= self._pausada_ate:
            await self.enviar(membro)

    async def enviar(self, membro: discord.Member) -> bool:
        configuracao = await self.database.get_settings(membro.guild.id)
        return await enviar_cartao(
            membro,
            canal_id=configuracao.welcome_channel_id or CANAL_ID,
            titulo=TITULO,
            mensagem=configuracao.welcome_template or MENSAGEM,
            banner=BANNER,
            mencionar=True,
            destaques=criar_destaques(membro.guild),
        )
