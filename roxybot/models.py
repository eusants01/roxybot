from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEFAULT_WELCOME_TEMPLATE = (
    "╭・˚₊‧꒰ა BEM-VINDO(A) AO CONNECT CLUB! ໒꒱ ‧₊˚・╮\n\n"
    "`💫` **{user}, que bom ter você com a gente!**\n"
    "*Prepare-se para conhecer pessoas, fazer novas amizades, participar de calls, jogar e trocar ideia. "
    "Chegue junto, encontre sua galera e faça do Connect Club o seu cantinho.*\n\n"
    "`📌` Antes de começar, passe nas regras e dê uma olhada nos canais para descobrir tudo o que está rolando por aqui.\n\n"
    "Sinta-se em casa — a próxima boa conversa pode começar com você. 💜\n\n"
    "╰・˚₊‧꒰ა CONNECT! ໒꒱ ‧₊˚・╯"
)

DEFAULT_LEAVE_TEMPLATE = (
    "╭・˚₊‧꒰ა ATÉ LOGO, {user_name}! ໒꒱ ‧₊˚・╮\n\n"
    "`🌙` **{user_name} está saindo do Connect Club.**\n"
    "*Valeu por dividir conversas, calls e partidas com a gente. A sua galera fica por aqui, e a porta continua aberta.*\n\n"
    "`💜` Volte quando quiser — vai ser muito bom te receber de novo!\n\n"
    "╰・˚₊‧꒰ა CONNECT! ໒꒱ ‧₊˚・╯"
)

LEGACY_WELCOME_TEMPLATE = (
    "✦ {user}, seja bem-vindo(a) ao **{server}**! A Roxy já separou seu lugar — "
    "chega mais e entra na conversa. 💜"
)
LEGACY_LEAVE_TEMPLATE = (
    "🌙 **{user_name}** se despediu do **{server}**. A porta continua aberta. Até logo! 💜"
)


class Base(DeclarativeBase):
    pass


class GuildSettings(Base):
    """Per-server settings for welcome and departure messages."""

    __tablename__ = "guild_settings"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    welcome_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    leave_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    welcome_template: Mapped[str] = mapped_column(Text, nullable=False, default=DEFAULT_WELCOME_TEMPLATE)
    leave_template: Mapped[str] = mapped_column(Text, nullable=False, default=DEFAULT_LEAVE_TEMPLATE)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class MemberEvent(Base):
    """A simple audit trail for joins and departures."""

    __tablename__ = "member_events"
    __table_args__ = (
        CheckConstraint("event_type IN ('join', 'leave')", name="ck_member_events_type"),
        Index("ix_member_events_guild_created", "guild_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    member_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
