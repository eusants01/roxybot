"""Resposta única para qualquer erro de comando, para a Roxy nunca ficar muda."""

import logging
import math
from difflib import get_close_matches

import discord
from discord.ext import commands

from ..utils.componentes import responder

log = logging.getLogger(__name__)


class Erros(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_command_error(self, ctx: commands.Context, erro: commands.CommandError) -> None:
        texto = self._explicar(ctx, erro)
        if texto is None:
            return
        try:
            await responder(ctx, texto)
        except discord.HTTPException:
            log.exception("Não consegui responder no canal %s", ctx.channel.id)

    def _explicar(self, ctx: commands.Context, erro: commands.CommandError) -> str | None:
        """Texto para quem usou o comando, ou None quando não cabe resposta."""
        ajuda = f"`{ctx.clean_prefix}ajuda-roxy`"
        if isinstance(erro, commands.CommandNotFound):
            if ctx.prefix != self.bot.prefixo:
                return None  # Mencionaram a Roxy para conversar, não para usar um comando.
            # Outros bots podem usar o mesmo prefixo: só responde se parecer um comando daqui.
            parecidos = get_close_matches(
                (ctx.invoked_with or "").lower(), self.bot.all_commands, n=1, cutoff=0.75
            )
            if not parecidos:
                return None
            return f"Você quis dizer `{ctx.clean_prefix}{parecidos[0]}`? Veja todos em {ajuda}."
        if isinstance(erro, commands.NoPrivateMessage):
            return "Meus comandos só funcionam dentro do servidor."
        if isinstance(erro, commands.CommandOnCooldown):
            return f"Aguarde **{math.ceil(erro.retry_after)}s** para usar esse comando de novo."
        if isinstance(erro, commands.MissingPermissions):
            return "Você precisa da permissão **Gerenciar Servidor** para usar esse comando."
        if isinstance(erro, commands.MissingRequiredArgument):
            return f"Faltou completar o comando. Veja os exemplos em {ajuda}."
        if isinstance(erro, commands.ChannelNotFound):
            return "Não encontrei esse canal. Mencione um canal de texto deste servidor."
        if isinstance(erro, commands.MemberNotFound):
            return "Não encontrei esse membro. Mencione alguém deste servidor."
        if isinstance(erro, commands.UserNotFound):
            return "Não encontrei essa pessoa. Mencione ou mande o ID."
        if isinstance(erro, commands.UserInputError):
            return f"Não entendi o comando. Veja os exemplos em {ajuda}."

        if isinstance(erro, commands.CheckFailure):
            return str(erro)

        original = getattr(erro, "original", erro)
        log.error("Erro no comando %s", ctx.command, exc_info=original)
        return "Algo deu errado ao executar esse comando. O erro ficou registrado nos logs."
