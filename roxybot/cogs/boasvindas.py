"""Boas-vindas: textos, banner e evento de entrada."""

import time

import discord
from discord.ext import commands

from ..database import Database
from ..textos import Campo, Editavel, Mensagem
from ..utils.envio import PASTA_BANNERS, enviar_cartao, montar_cartao

# Canal padrão. O comando !configurar-boasvindas tem prioridade sobre ele.
CANAL_ID = 1400513168673079388
CANAL_REGRAS_ID = 1569743571513516042
CANAL_BOOSTERS_ID = 1588280258669445274

# ─── TEXTOS PARA EDITAR ──────────────────────────────────────────────────
# Dá para mudar por aqui ou no Discord, com !editar. O que for salvo por lá tem prioridade.
# {user} menciona, {user_name} é o nome, {server} o servidor e {member_count} o total de membros.
TITULO = "<a:lucid_007:1588010275804684328> Boas-vindas ao Connect Club!"

MENSAGEM = """\
Oi, {user}! Eu sou a **Roxy**. <a:emoji_1432:1588288343521763451>

Dá uma olhada nas **regras** e vem se apresentar no chat. \
Pra quebrar o gelo, *o que você anda jogando?*"""

# Os botões do cartão: canal, emoji, nome do botão e descrição.
DESTAQUES = (
    (CANAL_REGRAS_ID, "<a:lucidanimed:1588288345748938935>", "Regras", "-# Leia as regras do servidor."),
    (CANAL_BOOSTERS_ID, "<a:lucidanimed:1588288345748938935>", "Boosters", "-# Confira as oportunidades para boosters."),
)

BANNER = PASTA_BANNERS / "boasvindas.png"
# ─── FIM DOS TEXTOS ──────────────────────────────────────────────────────

TEXTOS = Mensagem(
    chave="boasvindas",
    nome="Boas-vindas",
    icone="👋",
    descricao="Quando alguém entra no servidor",
    marcadores=("user", "user_name", "server", "member_count"),
    campos={
        "titulo": Campo("Título", TITULO, curto=True, obrigatorio=True, maximo=150),
        "mensagem": Campo("Mensagem", MENSAGEM, "{user} menciona quem entrou. {member_count} é o total.", obrigatorio=True),
    },
)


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
        self.textos = database.textos
        self._pausada_ate = 0.0

    def editaveis(self) -> tuple[Editavel, ...]:
        return (Editavel(TEXTOS, _previa, _no_ar),)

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
        textos = self.textos.de(membro.guild.id, TEXTOS)
        return await enviar_cartao(
            membro,
            canal_id=configuracao.welcome_channel_id or CANAL_ID,
            titulo=textos["titulo"],
            mensagem=textos["mensagem"],
            banner=BANNER,
            mencionar=True,
            destaques=criar_destaques(membro.guild),
        )


def _previa(membro: discord.Member, textos: dict[str, str]) -> discord.ui.LayoutView:
    return montar_cartao(membro, textos["titulo"], textos["mensagem"], destaques=criar_destaques(membro.guild))


async def _no_ar(servidor: discord.Guild) -> str:
    return "Já vale para a próxima pessoa que entrar."
