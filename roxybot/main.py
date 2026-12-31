import asyncio
import logging

import discord
from discord.ext import commands

from .cogs.boasvindas import BoasVindas
from .cogs.notificarbooster import NotificarBooster
from .cogs.presenca import Presenca
from .cogs.saida import Saida
from .cogs.setup import SetupCommands
from .cogs.vantagensbooster import VantagensBooster
from .config import load_config
from .database import Database

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


class RoxyBot(commands.Bot):
    def __init__(self, database: Database, prefix: str) -> None:
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.voice_states = True
        super().__init__(
            command_prefix=commands.when_mentioned_or(prefix),
            intents=intents,
            help_command=None,
        )
        self.database = database

    async def setup_hook(self) -> None:
        boasvindas = BoasVindas(self.database)
        saida = Saida(self.database)
        vantagens_booster = VantagensBooster(self, self.database)
        notificar_booster = NotificarBooster(self, self.database)
        await self.add_cog(boasvindas)
        await self.add_cog(saida)
        await self.add_cog(vantagens_booster)
        await self.add_cog(notificar_booster)
        await self.add_cog(
            SetupCommands(
                self.database,
                boasvindas,
                saida,
                vantagens_booster,
                notificar_booster,
            )
        )
        await self.add_cog(Presenca(self))

    async def on_ready(self) -> None:
        logging.getLogger("roxybot").info("Roxy conectada como %s", self.user)


async def run_bot() -> None:
    config = load_config()
    if not config.discord_token:
        raise RuntimeError(
            "DISCORD_TOKEN não foi configurado. Defina essa variável no ambiente do bot."
        )

    database = Database(config.database_url)
    await database.initialize()
    bot = RoxyBot(database, config.command_prefix)
    try:
        await bot.start(config.discord_token)
    finally:
        await bot.close()
        await database.close()


def main() -> None:
    asyncio.run(run_bot())
