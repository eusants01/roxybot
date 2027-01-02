"""Painel V2 com as vantagens de Booster e Contribuidor Premium."""

import asyncio

import discord
from discord.ext import commands

from ..database import Database
from ..utils.componentes import COR_ROXY, responder
from ..utils.envio import buscar_canal
from ..utils.paineis_booster import publicar_painel

CANAL_BENEFICIOS_ID = 1588280258669445274


def criar_painel_vantagens(imagem_url: str | None) -> discord.ui.LayoutView:
    """Monta o painel de vantagens usando apenas Componentes V2."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    if imagem_url:
        banner = discord.MediaGalleryItem(imagem_url, description="Booster — benefícios e vantagens")
        cartao.add_item(discord.ui.MediaGallery(banner))
    cartao.add_item(
        discord.ui.TextDisplay(
            "## <a:emoji_1432:1588288343521763451> Apoie o __Connect Club__\n"
            "-# Escolha seu nível de apoio e aproveite vantagens especiais na comunidade."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "<@&1564125832350408795>\n"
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
    """O painel só é enviado ou atualizado pelo comando !painel-vantagens."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._trava = asyncio.Lock()

    @commands.command(name="painel-vantagens")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def painel_vantagens(self, ctx: commands.Context) -> None:
        """Envia o painel ao canal de benefícios ou atualiza o que já está lá."""
        canal = await buscar_canal(ctx.guild, CANAL_BENEFICIOS_ID)
        publicado = False
        if canal is not None:
            async with self._trava:
                publicado = await publicar_painel(
                    canal, self.database, criar_painel_vantagens, atualizar=True
                )
        if publicado:
            await responder(ctx, f"Painel de vantagens publicado em <#{CANAL_BENEFICIOS_ID}>.")
        else:
            await responder(
                ctx,
                f"Não consegui publicar em <#{CANAL_BENEFICIOS_ID}>. Preciso das permissões "
                "**Ver canal**, **Enviar mensagens**, **Anexar arquivos** e **Ver histórico**.",
            )
