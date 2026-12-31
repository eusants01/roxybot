"""Boas-vindas: textos, banner e evento de entrada."""

import discord
from discord.ext import commands

from ..database import Database
from ..utils.envio import PASTA_BANNERS, enviar_cartao

# Canal padrão. O comando !configurar-boasvindas tem prioridade sobre ele.
CANAL_ID = 1400513168673079388

# Placeholders: {user}, {user_name}, {server}, {member_count}
TITULO = "NOVA CONEXÃO DETECTADA"

MENSAGEM = """\
╭・˚₊‧꒰ა BEM-VINDO(A) AO CONNECT CLUB! ໒꒱ ‧₊˚・╮

`💫` **{user}, que bom ter você com a gente!**
*Prepare-se para conhecer pessoas, fazer novas amizades, participar de calls, jogar e trocar ideia. \
Chegue junto, encontre sua galera e faça do Connect Club o seu cantinho.*

`📌` Antes de começar, passe nas regras e dê uma olhada nos canais para descobrir tudo o que está \
rolando por aqui.

Sinta-se em casa — a próxima boa conversa pode começar com você. 💜

╰・˚₊‧꒰ა CONNECT! ໒꒱ ‧₊˚・╯"""

RODAPE = "Você é o membro nº {member_count} • Connect Club"

BANNER = PASTA_BANNERS / "boasvindas.png"


class BoasVindas(commands.Cog):
    """Registra a entrada e envia as boas-vindas da Roxy."""

    def __init__(self, database: Database) -> None:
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
        return await enviar_cartao(
            membro,
            canal_id=configuracao.welcome_channel_id or CANAL_ID,
            titulo=TITULO,
            mensagem=configuracao.welcome_template or MENSAGEM,
            rodape=RODAPE,
            banner=BANNER,
            mencionar=True,
        )
