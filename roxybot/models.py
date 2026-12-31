from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class GuildSettings(Base):
    """Per-server settings for welcome and departure messages."""

    __tablename__ = "guild_settings"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    welcome_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    leave_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Vazio = usa a MENSAGEM padrão de cogs/boasvindas.py ou cogs/saida.py.
    welcome_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    leave_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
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


class PanelPublication(Base):
    """Keeps the ID of a fixed panel so startup does not publish duplicates."""

    __tablename__ = "panel_publications"

    channel_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
