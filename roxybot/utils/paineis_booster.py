"""Banner Booster e publicação de painéis fixos, sem duplicar mensagens."""

import logging
from collections.abc import Callable
from pathlib import Path

import discord

from ..database import Database
from .envio import PASTA_BANNERS

log = logging.getLogger(__name__)

# Usado no painel de vantagens, no mural e em cada aviso de impulso.
BANNER_BOOSTERS = PASTA_BANNERS / "boosters.jpg"


async def publicar_painel(
    canal: discord.TextChannel | discord.Thread,
    database: Database,
    criar_layout: Callable[[str | None], discord.ui.LayoutView],
    *,
    atualizar: bool,
    banner: Path = BANNER_BOOSTERS,
) -> bool:
    """Publica o painel ou reaproveita o que já existe no canal.

    Com `atualizar=True`, edita a mensagem existente ou publica outra se ela foi
    apagada. Com `False`, publica só na primeira vez: se alguém apagar, não volta.
    """
    # Sem o arquivo, sai só o texto: um painel não pode parar por causa de uma imagem.
    tem_banner = banner.is_file()
    if not tem_banner:
        log.error("Banner de painel não encontrado: %s", banner)
    url_banner = f"attachment://{banner.name}" if tem_banner else None
    sem_mencoes = discord.AllowedMentions.none()
    try:
        id_salvo = await database.get_panel_message_id(canal.id)
        if id_salvo is not None:
            try:
                existente = await canal.fetch_message(id_salvo)
                if atualizar:
                    await existente.edit(
                        attachments=[discord.File(banner)] if tem_banner else [],
                        view=criar_layout(url_banner),
                        allowed_mentions=sem_mencoes,
                    )
                return True
            except discord.NotFound:
                if not atualizar:
                    return True
                log.info("O painel do canal %s foi apagado. Vou publicar outro.", canal.id)

        nova = await canal.send(
            view=criar_layout(url_banner),
            files=[discord.File(banner)] if tem_banner else [],
            allowed_mentions=sem_mencoes,
        )
    except discord.HTTPException:
        log.exception("Falha ao publicar o painel no canal %s", canal.id)
        return False

    await database.save_panel_message_id(canal.id, nova.id)
    return True
