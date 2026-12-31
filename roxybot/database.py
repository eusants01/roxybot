from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from .models import (
    Base,
    DEFAULT_LEAVE_TEMPLATE,
    DEFAULT_WELCOME_TEMPLATE,
    LEGACY_LEAVE_TEMPLATE,
    LEGACY_WELCOME_TEMPLATE,
    GuildSettings,
    MemberEvent,
)


class Database:
    def __init__(self, url: str) -> None:
        self.engine: AsyncEngine = create_async_engine(
            normalize_database_url(url),
            pool_pre_ping=True,
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def initialize(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.execute(
                update(GuildSettings)
                .where(GuildSettings.welcome_template == LEGACY_WELCOME_TEMPLATE)
                .values(welcome_template=DEFAULT_WELCOME_TEMPLATE)
            )
            await connection.execute(
                update(GuildSettings)
                .where(GuildSettings.leave_template == LEGACY_LEAVE_TEMPLATE)
                .values(leave_template=DEFAULT_LEAVE_TEMPLATE)
            )

    async def close(self) -> None:
        await self.engine.dispose()

    async def get_settings(self, guild_id: int) -> GuildSettings:
        async with self.sessions() as session:
            settings = await session.get(GuildSettings, guild_id)
            if settings is None:
                settings = GuildSettings(guild_id=guild_id)
                session.add(settings)
                await session.commit()
                await session.refresh(settings)
            return settings

    async def update_settings(self, guild_id: int, **values: object) -> GuildSettings:
        async with self.sessions() as session:
            settings = await session.get(GuildSettings, guild_id)
            if settings is None:
                settings = GuildSettings(guild_id=guild_id)
                session.add(settings)
            for key, value in values.items():
                if not hasattr(settings, key):
                    raise ValueError(f"Campo de configuração desconhecido: {key}")
                setattr(settings, key, value)
            await session.commit()
            await session.refresh(settings)
            return settings

    async def record_event(
        self, *, guild_id: int, member_id: int, event_type: str, display_name: str
    ) -> None:
        if event_type not in {"join", "leave"}:
            raise ValueError("event_type precisa ser 'join' ou 'leave'")
        async with self.sessions() as session:
            session.add(
                MemberEvent(
                    guild_id=guild_id,
                    member_id=member_id,
                    event_type=event_type,
                    display_name=display_name[:100],
                )
            )
            await session.commit()

    async def event_counts(self, guild_id: int) -> tuple[int, int]:
        async with self.sessions() as session:
            rows = await session.execute(
                select(MemberEvent.event_type, func.count(MemberEvent.id))
                .where(MemberEvent.guild_id == guild_id)
                .group_by(MemberEvent.event_type)
            )
            counts = dict(rows.all())
        return int(counts.get("join", 0)), int(counts.get("leave", 0))


def normalize_database_url(url: str) -> str:
    """Accept Railway's standard PostgreSQL URL and SQLAlchemy async URLs."""
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgresql://")
    return url
