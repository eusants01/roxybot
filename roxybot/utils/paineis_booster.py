"""Envio e atualização dos painéis fixos de apoio do Connect Club."""

import logging
from collections.abc import Callable

import discord
from discord.ext import commands

from ..database import Database
from .envio import PASTA_BANNERS

log = logging.getLogger(__name__)
BANNER_BOOSTERS = PASTA_BANNERS / "boosters.png"


async def publicar_painel_booster(
    bot: commands.Bot,
    database: Database,
    canal_id: int,
    criar_layout: Callable[[str], discord.ui.LayoutView],
    *,
    substituir: bool,
) -> bool:
    """Publica um painel V2 e persiste seu ID para evitar duplicatas."""
    if not BANNER_BOOSTERS.is_file():
        log.error("Banner Booster não encontrado: %s", BANNER_BOOSTERS)
        return False

    canal = bot.get_channel(canal_id)
    if canal is None:
        try:
            canal = await bot.fetch_channel(canal_id)
        except discord.HTTPException:
            log.exception("Não foi possível acessar o canal %s", canal_id)
            return False
    if not isinstance(canal, (discord.TextChannel, discord.Thread)):
        log.error("O canal %s não aceita mensagens de texto", canal_id)
        return False

    mensagem_anterior = None
    id_anterior = await database.get_panel_message_id(canal_id)
    if id_anterior is not None:
        try:
            mensagem_anterior = await canal.fetch_message(id_anterior)
        except discord.NotFound:
            mensagem_anterior = None
        except discord.HTTPException:
            log.exception("Não foi possível localizar o painel salvo no canal %s", canal_id)
            return False
        if mensagem_anterior is not None and not substituir:
            return True

    nome_arquivo = BANNER_BOOSTERS.name
    arquivo = discord.File(BANNER_BOOSTERS, filename=nome_arquivo)
    layout = criar_layout(f"attachment://{nome_arquivo}")

    # Editar a mensagem que já existe evita acumular painéis e não exige
    # Manage Messages para apagar a versão anterior.
    if mensagem_anterior is not None:
        try:
            await mensagem_anterior.edit(
                content=None,
                embeds=[],
                attachments=[arquivo],
                view=layout,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return True
        except discord.NotFound:
            # A mensagem pode ter sido apagada entre o fetch e o edit.
            arquivo.close()
            arquivo = discord.File(BANNER_BOOSTERS, filename=nome_arquivo)
            layout = criar_layout(f"attachment://{nome_arquivo}")
        except discord.HTTPException:
            log.exception("Falha ao atualizar o painel salvo no canal %s", canal_id)
            return False

    try:
        mensagem_nova = await canal.send(
            view=layout,
            files=[arquivo],
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.exception("Falha ao publicar o painel Booster no canal %s", canal_id)
        return False

    try:
        await database.save_panel_message_id(canal_id, mensagem_nova.id)
    except Exception:
        log.exception("Painel enviado, mas não consegui salvar sua mensagem no banco")
        try:
            await mensagem_nova.delete()
        except discord.HTTPException:
            log.exception("Não consegui remover o painel sem registro no banco")
        return False

    return True
