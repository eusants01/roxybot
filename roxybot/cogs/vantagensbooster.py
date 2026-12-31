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
            "## 💜 Apoie o Connect Club\n"
            "Escolha seu nível de apoio e aproveite vantagens especiais na comunidade."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "### 🚀 Booster\n"
            "Impulsione o servidor para liberar:\n"
            "• Permissão para enviar **arquivos e links**;\n"
            "• Uso de **figurinhas externas**;\n"
            "• **25% de desconto** na compra de cargos;\n"
            "• Permissão para abrir uma **call privada** para você e seus amigos."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "### 💎 Contribuidor Premium\n"
            "Inclui as vantagens do Booster e ainda oferece:\n"
            "• **50% de desconto** na criação de cargos, famílias e calls privadas;\n"
            "• Permissão para enviar **áudio**;\n"
            "• Liberdade para **alterar o apelido**;\n"
            "• Uso de **emojis externos**."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "-# Seu apoio ajuda o Connect Club a continuar crescendo. Valeu por fazer parte!"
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

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Publica o painel uma vez; o banco impede duplicatas em reinícios."""
        try:
            await self.publicar_painel(substituir=False)
        except Exception:
            log.exception("Falha ao verificar o painel de vantagens")
