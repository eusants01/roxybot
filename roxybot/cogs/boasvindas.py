import logging

import discord
from discord.ext import commands

from ..database import Database
from .mensagens import PROJECT_ROOT, enviar_mensagem_com_banner

log = logging.getLogger(__name__)
BANNER_BOAS_VINDAS = PROJECT_ROOT / "assets" / "banners" / "boasvindas.png"


class BoasVindas(commands.Cog):
    """Registra a entrada e envia a mensagem ilustrada da Roxy."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database

    @commands.Cog.listener()
    async def on_member_join(self, membro: discord.Member) -> None:
        await self.database.record_event(
            guild_id=membro.guild.id,
            member_id=membro.id,
            event_type="join",
            display_name=membro.display_name,
        )
        await self.enviar(membro)

    async def enviar(self, membro: discord.Member) -> bool:
        configuracao = await self.database.get_settings(membro.guild.id)
        return await enviar_mensagem_com_banner(
            self.bot,
            membro,
            canal_id=configuracao.welcome_channel_id,
            modelo=configuracao.welcome_template,
            tipo="boas-vindas",
            banner=BANNER_BOAS_VINDAS,
            titulo="NOVA CONEXÃO DETECTADA",
            rodape=f"Você é o membro nº {membro.guild.member_count or 0} • Connect Club",
        )
