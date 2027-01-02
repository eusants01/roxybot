"""Preenchimento dos textos e envio dos cartões de entrada e saída."""

import logging
import re
from collections.abc import Sequence
from pathlib import Path

import discord

from .componentes import COR_ROXY, criar_cartao_membro

log = logging.getLogger(__name__)

# Todos os banners são carregados somente da pasta assets da raiz do projeto.
PASTA_BANNERS = Path(__file__).resolve().parents[2] / "assets" / "banners"


def preencher(modelo: str, membro: discord.Member) -> str:
    """Troca os placeholders conhecidos e mantém qualquer outro texto entre chaves."""
    valores = {
        "user": membro.mention,
        "user_name": discord.utils.escape_markdown(membro.display_name),
        "server": discord.utils.escape_markdown(membro.guild.name),
        "member_count": str(membro.guild.member_count or 0),
    }
    return re.sub(r"\{(\w+)\}", lambda achado: valores.get(achado[1], achado[0]), modelo)


async def buscar_canal(
    servidor: discord.Guild, canal_id: int
) -> discord.TextChannel | discord.Thread | None:
    canal = servidor.get_channel_or_thread(canal_id)
    if canal is None:
        try:
            canal = await servidor.fetch_channel(canal_id)
        except (discord.HTTPException, discord.InvalidData):
            log.exception("Não foi possível acessar o canal configurado (%s)", canal_id)
            return None
    if not isinstance(canal, (discord.TextChannel, discord.Thread)):
        log.error("O canal configurado (%s) não aceita mensagens de texto", canal_id)
        return None
    return canal


def montar_cartao(
    membro: discord.Member,
    titulo: str,
    mensagem: str,
    *,
    imagem_url: str | None = None,
    cor: discord.Colour = COR_ROXY,
    destaques: Sequence[discord.ui.Section] = (),
) -> discord.ui.LayoutView:
    return criar_cartao_membro(
        titulo=preencher(titulo, membro),
        texto=preencher(mensagem, membro),
        avatar_url=membro.display_avatar.url,
        imagem_url=imagem_url,
        cor=cor,
        destaques=destaques,
    )


async def enviar_cartao(
    membro: discord.Member,
    *,
    canal_id: int,
    titulo: str,
    mensagem: str,
    banner: Path,
    mencionar: bool,
    cor: discord.Colour = COR_ROXY,
    destaques: Sequence[discord.ui.Section] = (),
) -> bool:
    """Envia o cartão no canal configurado. Retorna False se não foi possível."""
    canal = await buscar_canal(membro.guild, canal_id)
    if canal is None:
        return False

    arquivos = []
    if banner.is_file():
        arquivos.append(discord.File(banner, filename=banner.name))
    else:
        log.error("Banner não encontrado: %s", banner)

    imagem_url = f"attachment://{arquivos[0].filename}" if arquivos else None
    cartao = montar_cartao(membro, titulo, mensagem, imagem_url=imagem_url, cor=cor, destaques=destaques)
    try:
        await canal.send(
            view=cartao,
            files=arquivos,
            allowed_mentions=discord.AllowedMentions(
                users=[membro] if mencionar else False,
                roles=False,
                everyone=False,
                replied_user=False,
            ),
        )
    except discord.HTTPException:
        log.exception("Falha ao enviar mensagem para o canal %s", canal_id)
        return False
    return True
