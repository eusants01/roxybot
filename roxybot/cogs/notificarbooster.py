"""Registro de novos impulsos e comando de teste do Booster."""

import asyncio
import logging

import discord
from discord.ext import commands

from ..database import Database
from ..equipe import CANAL_GERENCIA_ID
from ..utils.componentes import COR_ROXY, criar_aviso, responder
from ..utils.envio import buscar_canal
from ..utils.paineis_booster import BANNER_BOOSTERS, publicar_painel

log = logging.getLogger(__name__)
CANAL_IMPULSOS_ID = 1588246830645383360


def criar_painel_impulsos(imagem_url: str | None) -> discord.ui.LayoutView:
    """Cartão V2 fixo que identifica o mural de impulsos."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    if imagem_url:
        banner = discord.MediaGalleryItem(imagem_url, description="Booster — mural de impulsos")
        cartao.add_item(discord.ui.MediaGallery(banner))
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "## ✨ Mural de impulsos\n"
            "Cada novo impulso no **Connect Club** será registrado aqui pela Roxy.\n"
            "Obrigado por fortalecer a comunidade e ajudar o clube a crescer! 💜"
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def criar_notificacao_impulso(
    membro: discord.Member, *, imagem_url: str | None = None, teste: bool = False
) -> discord.ui.LayoutView:
    """Cria o cartão V2 de um impulso real ou de um teste identificado."""
    if teste:
        titulo = "## ╭・˚₊‧꒰ა 🧪 TESTE DE IMPULSO ໒꒱‧₊˚・╮"
        mensagem = (
            f"୨୧ {membro.mention}, este é o cartão de teste da Roxy!\n"
            "-# Este aviso é um teste; nenhum impulso real foi registrado."
        )
    else:
        momento = int(membro.premium_since.timestamp()) if membro.premium_since else None
        quando = f"\n-# Registrado <t:{momento}:R>." if momento else ""
        titulo = "## ╭・˚₊‧꒰ა ✦ NOVO IMPULSO ✦ ໒꒱‧₊˚・╮"
        mensagem = (
            f"୨୧ {membro.mention} fortaleceu o **CONNECT CLUB**!\n"
            "╰┈➤ O clube ganhou mais brilho com o seu apoio. 💜\n"
            "✧ A Roxy agradece por ajudar nossa comunidade a crescer!"
            f"{quando}"
        )

    cartao = discord.ui.Container(accent_color=COR_ROXY)
    if imagem_url:
        cartao.add_item(
            discord.ui.MediaGallery(
                discord.MediaGalleryItem(
                    imagem_url,
                    description="Roxy comemora um novo impulso no Connect Club",
                )
            )
        )
        cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.Section(
            f"{titulo}\n{mensagem}",
            accessory=discord.ui.Thumbnail(
                membro.display_avatar.url,
                description=f"Avatar de {membro.display_name}",
            ),
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


class NotificarBooster(commands.Cog):
    """Mantém o mural, registra impulsos reais e oferece o teste de entrega."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self._trava = asyncio.Lock()

    async def enviar(self, membro: discord.Member, *, teste: bool = False) -> bool:
        """Envia o aviso de impulso. Sem o banner, o aviso sai só com o texto."""
        canal = await buscar_canal(membro.guild, CANAL_IMPULSOS_ID)
        if canal is None:
            return False
        arquivos = []
        if BANNER_BOOSTERS.is_file():
            arquivos.append(discord.File(BANNER_BOOSTERS))
        else:
            log.error("Banner Booster não encontrado: %s", BANNER_BOOSTERS)
        imagem_url = f"attachment://{BANNER_BOOSTERS.name}" if arquivos else None
        try:
            await canal.send(
                view=criar_notificacao_impulso(membro, imagem_url=imagem_url, teste=teste),
                files=arquivos,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.exception("Falha ao avisar o impulso no canal %s", CANAL_IMPULSOS_ID)
            return False
        return True

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Publica o cabeçalho do mural uma única vez. Se alguém apagar, ele não volta."""
        canal = self.bot.get_channel(CANAL_IMPULSOS_ID)
        if not isinstance(canal, discord.TextChannel):
            log.error("Mural de impulsos (%s) indisponível. Confira o ID e o acesso.", CANAL_IMPULSOS_ID)
            return
        async with self._trava:
            await publicar_painel(canal, self.database, criar_painel_impulsos, atualizar=False)

    @commands.Cog.listener()
    async def on_member_update(self, antes: discord.Member, depois: discord.Member) -> None:
        """Comemora quem começa a impulsionar e avisa a gerência quando alguém para."""
        if antes.premium_since is None and depois.premium_since is not None:
            await self.enviar(depois)
        elif antes.premium_since is not None and depois.premium_since is None:
            await self._avisar_fim(depois)

    @staticmethod
    async def _avisar_fim(membro: discord.Member) -> None:
        """Só para a gerência: ninguém é cobrado em público por parar de impulsionar."""
        canal = await buscar_canal(membro.guild, CANAL_GERENCIA_ID)
        if canal is None:
            return
        aviso = f"💔 {membro.mention} (`{membro.name}`) parou de impulsionar. Vale conferir os cargos e as vantagens."
        try:
            await canal.send(view=criar_aviso(aviso), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.exception("Não consegui avisar a gerência sobre o fim de um impulso")

    @commands.command(name="teste-booster")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def testar_booster(
        self, ctx: commands.Context, membro: discord.Member = commands.Author
    ) -> None:
        """Envia ao mural um aviso identificado como teste."""
        if await self.enviar(membro, teste=True):
            await responder(ctx, f"Teste enviado em <#{CANAL_IMPULSOS_ID}>.")
        else:
            await responder(
                ctx,
                f"Não consegui enviar em <#{CANAL_IMPULSOS_ID}>. Confira minhas permissões nele.",
            )
