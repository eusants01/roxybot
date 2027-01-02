"""Cópia em texto de um atendimento que terminou."""

import io
from zoneinfo import ZoneInfo

import discord

from .texto import texto_da_mensagem

FUSO = ZoneInfo("America/Sao_Paulo")


async def transcrever(canal: discord.TextChannel, nome: str) -> discord.File:
    linhas = []
    async for mensagem in canal.history(limit=1000, oldest_first=True):
        anexos = "".join(f" [anexo: {anexo.filename}]" for anexo in mensagem.attachments)
        quando = mensagem.created_at.astimezone(FUSO)
        linhas.append(f"[{quando:%d/%m/%Y %H:%M}] {mensagem.author.name}: {texto_da_mensagem(mensagem)}{anexos}")
    return discord.File(io.BytesIO("\n".join(linhas).encode()), filename=nome)
