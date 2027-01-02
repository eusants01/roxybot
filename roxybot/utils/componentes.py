"""Peças visuais da Roxy. Tudo aqui usa Componentes V2 (LayoutView)."""

import logging
from collections.abc import Sequence

import discord
from discord.ext import commands

log = logging.getLogger(__name__)

COR_ROXY = discord.Color.from_str("#B84BFF")


def criar_aviso(texto: str, *, titulo: str | None = None) -> discord.ui.LayoutView:
    """Cartão simples, usado nas respostas dos comandos."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    if titulo:
        cartao.add_item(discord.ui.TextDisplay(f"## {titulo}"))
        cartao.add_item(discord.ui.Separator())
    cartao.add_item(discord.ui.TextDisplay(texto))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def criar_painel(
    *blocos: str, imagem_url: str | None = None, descricao: str = "", cor: discord.Colour = COR_ROXY, botoes: Sequence = ()
) -> discord.ui.LayoutView:
    """O desenho de todos os painéis: banner, seções separadas por linhas e botões no fim. Bloco vazio não aparece."""
    cartao = discord.ui.Container(accent_color=cor)
    if imagem_url:
        cartao.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(imagem_url, description=descricao or None)))
    for posicao, bloco in enumerate(filter(None, blocos)):
        if posicao:
            cartao.add_item(discord.ui.Separator())
        cartao.add_item(discord.ui.TextDisplay(bloco))
    if botoes:
        cartao.add_item(discord.ui.Separator())
        cartao.add_item(discord.ui.ActionRow(*botoes))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def criar_cartao_membro(
    *,
    titulo: str,
    texto: str,
    avatar_url: str,
    imagem_url: str | None,
    cor: discord.Colour = COR_ROXY,
    destaques: Sequence[discord.ui.Section] = (),
) -> discord.ui.LayoutView:
    """Mostra o banner, a mensagem ao lado do avatar e os canais opcionais."""
    cartao = discord.ui.Container(accent_color=cor)
    if imagem_url:
        cartao.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(imagem_url)))
    cartao.add_item(
        discord.ui.Section(
            f"## {titulo}",
            texto,
            accessory=discord.ui.Thumbnail(avatar_url, description="Foto de perfil do membro"),
        )
    )
    if destaques:
        cartao.add_item(discord.ui.Separator())
        for secao in destaques:
            cartao.add_item(secao)
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


async def dizer(interaction: discord.Interaction, texto: str) -> None:
    """Resposta que só quem clicou vê."""
    enviar = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    try:
        await enviar(view=criar_aviso(texto), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    except discord.NotFound:
        log.info("O canal foi apagado antes da resposta.")


async def responder(ctx: commands.Context, texto: str, *, titulo: str | None = None) -> None:
    """Responde a um comando sem notificar ninguém."""
    await ctx.send(
        view=criar_aviso(texto, titulo=titulo),
        # Se a mensagem do comando já foi apagada, responde sem a referência.
        reference=ctx.message.to_reference(fail_if_not_exists=False),
        mention_author=False,
        allowed_mentions=discord.AllowedMentions.none(),
    )
