"""Painel V2 com as vantagens de Booster e Contribuidor Premium."""

import asyncio
import logging
import math

import discord
from discord.ext import commands

from ..database import Database
from ..utils.componentes import COR_ROXY
from ..utils.paineis_booster import publicar_painel_booster

log = logging.getLogger(__name__)
CANAL_BENEFICIOS_ID = 1588280258669445274


def criar_painel_vantagens(imagem_url: str) -> discord.ui.LayoutView:
    """Monta o painel de vantagens usando apenas Componentes V2."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    cartao.add_item(
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(imagem_url, description="Booster — benefícios e vantagens")
        )
    )
    cartao.add_item(
        discord.ui.TextDisplay(
            "## <a:emoji_1432:1588288343521763451> Apoie o __Connect Club__\n"
            "-# Escolha seu nível de apoio e aproveite vantagens especiais na comunidade."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "<@&1588236911095316700>\n"
            " <a:lucidanimed:1588288345748938935> Permissão para enviar **arquivos e links**.\n"
            " <a:lucidanimed:1588288345748938935> Uso de **figurinhas externas**.\n"
            " <a:lucidanimed:1588288345748938935> **25% de desconto** na compra de cargos.\n"
            " <a:lucidanimed:1588288345748938935> Permissão para abrir uma **call privada** para você e seus amigos."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "<@&1588242034471469168>\n"
            " <a:lucidanimed:1588288345748938935> **50% de desconto** na criação de cargos, famílias e calls privadas.\n"
            " <a:lucidanimed:1588288345748938935> Permissão para enviar **áudio**.\n"
            " <a:lucidanimed:1588288345748938935> Liberdade para **alterar o apelido**.\n"
            " <a:lucidanimed:1588288345748938935> Uso de **emojis externos**."
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


class VantagensBooster(commands.Cog):
    """Publica e mantém somente o painel de vantagens."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self._painel_lock = asyncio.Lock()

    async def publicar_painel(self, *, substituir: bool) -> bool:
        async with self._painel_lock:
            publicado = await publicar_painel_booster(
                self.bot,
                self.database,
                CANAL_BENEFICIOS_ID,
                criar_painel_vantagens,
                substituir=substituir,
            )
        if not publicado:
            log.warning("O painel de vantagens não foi publicado no canal %s", CANAL_BENEFICIOS_ID)
        return publicado

    @commands.command(name="painel-vantagens", aliases=("painel-boosters",))
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def comando_painel_vantagens(self, ctx: commands.Context) -> None:
        """Publica somente o painel de vantagens no canal configurado."""
        publicado = await self.publicar_painel(substituir=True)
        if publicado:
            texto = f"Painel de vantagens atualizado somente em <#{CANAL_BENEFICIOS_ID}>."
        else:
            texto = (
                "Não consegui atualizar o painel de vantagens. Confira o banner em "
                "`assets/banners/boosters.png` e as permissões da Roxy no canal de benefícios."
            )
        await responder(ctx, texto, titulo="Painel de vantagens")

    @comando_painel_vantagens.error
    async def comando_painel_vantagens_error(
        self, ctx: commands.Context, erro: commands.CommandError
    ) -> None:
        if isinstance(erro, commands.CommandOnCooldown):
            segundos = max(1, math.ceil(erro.retry_after))
            await responder(ctx, f"Aguarde **{segundos}s** antes de atualizar o painel novamente.")
            return
        if isinstance(erro, commands.MissingPermissions):
            await responder(ctx, "Só alguém com **Gerenciar Servidor** pode atualizar as vantagens.")
            return
        if isinstance(erro, commands.NoPrivateMessage):
            return
        log.error(
            "Falha no comando !painel-vantagens: %s",
            erro,
            exc_info=(type(erro), erro, erro.__traceback__),
        )
        await responder(ctx, "Ocorreu um erro ao atualizar o painel de vantagens.")

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Publica o painel uma vez; o banco impede duplicatas em reinícios."""
        try:
            await self.publicar_painel(substituir=False)
        except Exception:
            log.exception("Falha ao verificar o painel de vantagens")
