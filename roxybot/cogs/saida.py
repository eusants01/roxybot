import logging

import discord
from discord.ext import commands

from ..database import Database
from .mensagens import PROJECT_ROOT, enviar_mensagem_com_banner

log = logging.getLogger(__name__)
BANNER_SAIDA = PROJECT_ROOT / "assets" / "banners" / "saida.png"


class Saida(commands.Cog):
    """Registra a saída e envia a despedida ilustrada da Roxy."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database

    @commands.Cog.listener()
    async def on_member_remove(self, membro: discord.Member) -> None:
        await self.database.record_event(
            guild_id=membro.guild.id,
            member_id=membro.id,
            event_type="leave",
            display_name=membro.display_name,
        )
        await self.enviar(membro)

    async def enviar(self, membro: discord.Member) -> bool:
        configuracao = await self.database.get_settings(membro.guild.id)
        return await enviar_mensagem_com_banner(
            self.bot,
            membro,
            canal_id=configuracao.leave_channel_id,
            modelo=configuracao.leave_template,
            tipo="saída",
            banner=BANNER_SAIDA,
            titulo="ATÉ A PRÓXIMA!",
            rodape="A porta do Connect Club fica aberta • Roxy",
        )
