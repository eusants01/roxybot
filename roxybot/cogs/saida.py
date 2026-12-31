"""Saída: textos, banner e evento de despedida."""

import discord
from discord.ext import commands

from ..database import Database
from ..utils.envio import PASTA_BANNERS, enviar_cartao

# Canal padrão. O comando !configurar-saida tem prioridade sobre ele.
CANAL_ID = 1567222080393711616

# Placeholders: {user}, {user_name}, {server}, {member_count}
TITULO = "<a:lucid_007:1588010275804684328> Até a próxima!"
COR = discord.Colour.from_str("#9966EE")

MENSAGEM = """\
**{user_name}** saiu do **Connect Club**.

Valeu por passar esse tempo com a gente! Se bater a saudade, \
é só chegar na call com um *“voltei!”* 💜"""

BANNER = PASTA_BANNERS / "saida.png"


class Saida(commands.Cog):
    """Registra a saída e envia a despedida da Roxy."""

    def __init__(self, database: Database) -> None:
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
        return await enviar_cartao(
            membro,
            canal_id=configuracao.leave_channel_id or CANAL_ID,
            titulo=TITULO,
            mensagem=configuracao.leave_template or MENSAGEM,
            banner=BANNER,
            mencionar=False,
            cor=COR,
        )
