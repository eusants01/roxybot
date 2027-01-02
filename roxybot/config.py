import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

from .loja.efi import ConfigEfi

load_dotenv()


@dataclass(frozen=True)
class Config:
    discord_token: str = field(repr=False)
    database_url: str = field(repr=False)
    command_prefix: str
    openai_key: str = field(repr=False)
    efi: ConfigEfi
    responsavel: str


def _ler(nome: str, padrao: str = "") -> str:
    return os.getenv(nome, "").strip() or padrao


def load_config() -> Config:
    return Config(
        discord_token=_ler("DISCORD_TOKEN"),
        database_url=_ler("DATABASE_URL", "sqlite+aiosqlite:///./roxybot.db"),
        command_prefix=_ler("COMMAND_PREFIX", "!"),
        openai_key=_ler("OPENAI_API_KEY"),
        efi=ConfigEfi(
            client_id=_ler("EFI_CLIENT_ID"),
            client_secret=_ler("EFI_CLIENT_SECRET"),
            certificado=_ler("EFI_CERTIFICADO"),
            chave=_ler("EFI_CHAVE_PIX"),
            ambiente=_ler("EFI_AMBIENTE", "producao").lower(),
        ),
        responsavel=_ler("LOJA_RESPONSAVEL"),
    )
