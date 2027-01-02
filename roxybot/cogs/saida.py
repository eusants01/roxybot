"""Saída: textos, banner e evento de despedida."""

import discord
from discord.ext import commands

from ..database import Database
from ..textos import Campo, Editavel, Mensagem
from ..utils.envio import PASTA_BANNERS, enviar_cartao, montar_cartao

# Canal padrão. O comando !configurar-saida tem prioridade sobre ele.
CANAL_ID = 1567222080393711616

# ─── TEXTOS PARA EDITAR ──────────────────────────────────────────────────
# Dá para mudar por aqui ou no Discord, com !editar. O que for salvo por lá tem prioridade.
# {user_name} é o nome, {server} o servidor e {member_count} o total de membros.
TITULO = "<a:lucid_007:1588010275804684328> Até a próxima!"
COR = discord.Colour.from_str("#9966EE")

MENSAGEM = """\
**{user_name}** saiu do **Connect Club**.

Valeu por passar esse tempo com a gente! Se bater a saudade, \
é só chegar na call com um *“voltei!”* 💜"""

BANNER = PASTA_BANNERS / "saida.png"
# ─── FIM DOS TEXTOS ──────────────────────────────────────────────────────

TEXTOS = Mensagem(
    chave="saida",
    nome="Saída",
    icone="🚪",
    descricao="Quando alguém sai do servidor",
    marcadores=("user", "user_name", "server", "member_count"),
    campos={
        "titulo": Campo("Título", TITULO, curto=True, obrigatorio=True, maximo=150),
        "mensagem": Campo("Mensagem", MENSAGEM, "{user_name} é o nome de quem saiu.", obrigatorio=True),
    },
)


class Saida(commands.Cog):
    """Registra a saída e envia a despedida da Roxy."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self.textos = database.textos

    def editaveis(self) -> tuple[Editavel, ...]:
        return (Editavel(TEXTOS, _previa, _no_ar),)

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
        textos = self.textos.de(membro.guild.id, TEXTOS)
        return await enviar_cartao(
            membro,
            canal_id=configuracao.leave_channel_id or CANAL_ID,
            titulo=textos["titulo"],
            mensagem=textos["mensagem"],
            banner=BANNER,
            mencionar=False,
            cor=COR,
        )


def _previa(membro: discord.Member, textos: dict[str, str]) -> discord.ui.LayoutView:
    return montar_cartao(membro, textos["titulo"], textos["mensagem"], cor=COR)


async def _no_ar(servidor: discord.Guild) -> str:
    return "Já vale para a próxima despedida."
