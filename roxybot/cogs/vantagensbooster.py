"""Painel V2 com as vantagens de Booster e Contribuidor Premium."""

import asyncio
import logging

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
            "Impulsione o servidor para liberar:\n"
            " <a:lucidanimed:1588288345748938935> Permissão para enviar **arquivos e links**;\n"
            " <a:lucidanimed:1588288345748938935> Uso de **figurinhas externas**;\n"
            " <a:lucidanimed:1588288345748938935> **25% de desconto** na compra de cargos;\n"
            " <a:lucidanimed:1588288345748938935> Permissão para abrir uma **call privada** para você e seus amigos."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "<@&1588242034471469168>\n"
            "Inclui as vantagens do Booster e ainda oferece:\n"
            " <a:lucidanimed:1588288345748938935> **50% de desconto** na criação de cargos, famílias e calls privadas;\n"
            " <a:lucidanimed:1588288345748938935> Permissão para enviar **áudio**;\n"
            " <a:lucidanimed:1588288345748938935> Liberdade para **alterar o apelido**;\n"
            " <a:lucidanimed:1588288345748938935> Uso de **emojis externos**."
        )
    )
    cartao.add_item(discord.ui.Separator())
    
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

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Publica o painel uma vez; o banco impede duplicatas em reinícios."""
        try:
            await self.publicar_painel(substituir=False)
        except Exception:
            log.exception("Falha ao verificar o painel de vantagens")
