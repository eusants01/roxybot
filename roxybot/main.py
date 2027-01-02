import asyncio
import logging
import signal
import sys

import discord
from discord.ext import commands

from .cogs.boasvindas import BoasVindas
from .cogs.conversa import Conversa
from .cogs.editor import Editor
from .cogs.enquetes import Enquetes
from .cogs.erros import Erros
from .cogs.moderacao import Moderacao
from .cogs.notificarbooster import NotificarBooster
from .cogs.parcerias import Parcerias
from .cogs.presenca import Presenca
from .cogs.protecao import Protecao
from .cogs.registro import Registro
from .cogs.relatorio import Relatorio
from .cogs.saida import Saida
from .cogs.setup import SetupCommands
from .cogs.storeclub import Storeclub
from .cogs.storeclub_gestao import StoreclubGestao
from .cogs.storeclub_testes import StoreclubTestes
from .cogs.suporte import Suporte
from .cogs.vantagensbooster import VantagensBooster
from .config import load_config
from .database import Database
from .loja.caixa import Caixa
from .loja.efi import ConfigEfi, Efi, EfiErro

# Em stdout: no Railway, tudo que sai em stderr aparece como erro.
logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
# Uma linha por chamada à OpenAI só polui; a conversa já registra tempo, tokens e custo.
logging.getLogger("httpx2").setLevel(logging.WARNING)
log = logging.getLogger("roxybot")


class RoxyBot(commands.Bot):
    def __init__(
        self, database: Database, prefix: str, openai_key: str = "", efi: ConfigEfi | None = None, responsavel: str = ""
    ) -> None:
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.voice_states = True
        super().__init__(
            command_prefix=commands.when_mentioned_or(prefix),
            intents=intents,
            help_command=None,
            case_insensitive=True,
            strip_after_prefix=True,
        )
        self.database = database
        self.prefixo = prefix
        self.openai_key = openai_key
        self.efi = efi or ConfigEfi()
        self.responsavel = responsavel

    async def setup_hook(self) -> None:
        boasvindas = BoasVindas(self.database)
        saida = Saida(self.database)
        await self.add_cog(Erros(self))
        await self.add_cog(boasvindas)
        await self.add_cog(saida)
        await self.add_cog(VantagensBooster(self.database))
        await self.add_cog(NotificarBooster(self, self.database))
        await self.add_cog(SetupCommands(self.database, boasvindas, saida))
        await self.add_cog(Presenca(self))
        moderacao = Moderacao(self, self.database)
        await self.add_cog(moderacao)
        await self.add_cog(Protecao(self, self.database, moderacao, boasvindas))
        suporte = Suporte(self, self.database)
        await self.add_cog(suporte)
        await self.add_cog(Registro(self.database, self))
        caixa = abrir_caixa(self.database, self.efi)
        await self.add_cog(Storeclub(self, self.database, caixa, self.responsavel))
        await self.add_cog(StoreclubGestao(self, self.database, caixa))
        await self.add_cog(StoreclubTestes(self, self.database, caixa, self.responsavel))
        await self.add_cog(Relatorio(self, self.database))
        conversa = Conversa(self, self.database, self.openai_key)
        await self.add_cog(conversa)
        await self.add_cog(Parcerias(self, self.database, conversa))
        await self.add_cog(Enquetes(self))
        await self.add_cog(Editor(self, self.database))

    async def on_ready(self) -> None:
        log.info(
            "Roxy conectada como %s, com %s comandos no prefixo %s",
            self.user,
            len(self.commands),
            self.prefixo,
        )


def abrir_caixa(database: Database, config: ConfigEfi) -> Caixa:
    """Sem as credenciais do banco, a Roxy liga do mesmo jeito: só não cobra."""
    try:
        efi = Efi(config)
    except EfiErro as erro:
        log.warning("Pix da loja desligado. %s", erro)
        return Caixa(database, None, str(erro))
    log.info("Pix da loja ligado ao Efí Bank (%s).", config.ambiente)
    return Caixa(database, efi)


async def run_bot() -> None:
    config = load_config()
    if not config.discord_token:
        raise RuntimeError(
            "DISCORD_TOKEN não foi configurado. Defina essa variável no ambiente do bot."
        )

    database = Database(config.database_url)
    await database.initialize()
    bot = RoxyBot(database, config.command_prefix, config.openai_key, config.efi, config.responsavel)
    encerrar_com_sigterm()
    try:
        await bot.start(config.discord_token)
    except asyncio.CancelledError:
        log.info("Encerrando a Roxy.")
    finally:
        await bot.close()
        await database.close()


def encerrar_com_sigterm() -> None:
    """Desconecta assim que a hospedagem pede.

    Sem isso, a versão antiga continua online durante o deploy e responde junto com a nova.
    """
    tarefa = asyncio.current_task()
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, tarefa.cancel)
    except NotImplementedError:
        pass  # O Windows não oferece este recurso; lá, use Ctrl+C.


def main() -> None:
    asyncio.run(run_bot())
