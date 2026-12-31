"""Peças visuais da Roxy. Tudo aqui usa Componentes V2 (LayoutView)."""

import discord
from discord.ext import commands

COR_ROXY = discord.Color.from_str("#B84BFF")


def criar_aviso(texto: str, *, titulo: str | None = None) -> discord.ui.LayoutView:
    """Cartão simples, usado nas respostas dos comandos."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    if titulo:
        cartao.add_item(discord.ui.TextDisplay(f"## {titulo}"))
        cartao.add_item(discord.ui.Separator())
    cartao.add_item(discord.ui.TextDisplay(texto))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def criar_cartao_membro(
    *, titulo: str, texto: str, rodape: str, avatar_url: str, imagem_url: str | None
) -> discord.ui.LayoutView:
    """Cartão ilustrado com avatar e banner, usado na entrada e na saída."""
    cartao = discord.ui.Container(
        discord.ui.Section(
            f"-# CONNECT CLUB • ROXY\n## {titulo}",
            texto,
            accessory=discord.ui.Thumbnail(avatar_url),
        ),
        accent_color=COR_ROXY,
    )
    if imagem_url:
        cartao.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(imagem_url)))
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(discord.ui.TextDisplay(f"-# {rodape}"))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


async def responder(ctx: commands.Context, texto: str, *, titulo: str | None = None) -> None:
    """Responde a um comando sem notificar ninguém."""
    await ctx.reply(
        view=criar_aviso(texto, titulo=titulo),
        mention_author=False,
        allowed_mentions=discord.AllowedMentions.none(),
    )
