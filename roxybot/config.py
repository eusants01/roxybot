import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    discord_token: str
    database_url: str
    command_prefix: str
    openai_key: str


def load_config() -> Config:
    return Config(
        discord_token=os.getenv("DISCORD_TOKEN", "").strip(),
        database_url=os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./roxybot.db").strip(),
        command_prefix=os.getenv("COMMAND_PREFIX", "!").strip() or "!",
        openai_key=os.getenv("OPENAI_API_KEY", "").strip(),
    )
