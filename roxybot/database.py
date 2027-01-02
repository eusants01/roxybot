import logging
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from .models import Base, GuildSettings, MemberEvent, PanelPublication, StoreclubCouponUse

log = logging.getLogger(__name__)

# SHA-256 dos textos padrão que versões anteriores gravavam no banco.
# Quem ainda tem um deles volta a usar a MENSAGEM do cog; textos personalizados ficam.
PADROES_ANTIGOS = {
    "3eb70ab512718445d839168f3f71a3ec65b9280cdb0ce801d30380d232211c13",  # boas-vindas
    "138d94fa561f890b3f5cd7604c7af414d036e368c20740747e766884706e73c2",  # boas-vindas, 1ª versão
    "4629945a2342a2550d331899588f9ea378c9245f97caf0a96466fd3ccb7fb867",  # saída
    "48d33d0ff0b391ed22a0710aaa5da4f7400b6770492c0b37f5fa6a84b8c27e9c",  # saída, 1ª versão
}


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
        await self._limpar_padroes_antigos()

    async def _limpar_padroes_antigos(self) -> None:
        async with self.sessions() as session:
            for settings in await session.scalars(select(GuildSettings)):
                if e_padrao_antigo(settings.welcome_template):
                    settings.welcome_template = ""
                if e_padrao_antigo(settings.leave_template):
                    settings.leave_template = ""
            await session.commit()

    async def close(self) -> None:
        await self.engine.dispose()

    async def get_settings(self, guild_id: int) -> GuildSettings:
        async with self.sessions() as session:
            settings = await session.get(GuildSettings, guild_id)
        # Só grava quando alguém configura algo; ler não cria registro.
        return settings or GuildSettings(guild_id=guild_id, welcome_template="", leave_template="")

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
        """Registra entrada ou saída. Uma falha aqui não impede o envio da mensagem."""
        if event_type not in {"join", "leave"}:
            raise ValueError("event_type precisa ser 'join' ou 'leave'")
        evento = MemberEvent(
            guild_id=guild_id,
            member_id=member_id,
            event_type=event_type,
            display_name=display_name[:100],
        )
        try:
            async with self.sessions() as session:
                session.add(evento)
                await session.commit()
        except (SQLAlchemyError, OSError):
            log.exception("Falha ao registrar %s do membro %s", event_type, member_id)

    async def event_counts(self, guild_id: int, since: datetime | None = None) -> tuple[int, int]:
        """Quantas entradas e saídas foram registradas, no total ou desde uma data."""
        query = select(MemberEvent.event_type, func.count(MemberEvent.id)).where(MemberEvent.guild_id == guild_id)
        if since is not None:
            query = query.where(MemberEvent.created_at >= since.astimezone(UTC))
        async with self.sessions() as session:
            rows = await session.execute(query.group_by(MemberEvent.event_type))
            counts = dict(rows.all())
        return int(counts.get("join", 0)), int(counts.get("leave", 0))

    async def get_panel_message_id(self, channel_id: int) -> int | None:
        async with self.sessions() as session:
            panel = await session.get(PanelPublication, channel_id)
            return panel.message_id if panel is not None else None

    async def save_panel_message_id(self, channel_id: int, message_id: int) -> None:
        async with self.sessions() as session:
            panel = await session.get(PanelPublication, channel_id)
            if panel is None:
                panel = PanelPublication(channel_id=channel_id, message_id=message_id)
                session.add(panel)
            else:
                panel.message_id = message_id
            await session.commit()

    async def reserve_storeclub_coupon(
        self, guild_id: int, user_id: int, code: str, *, ticket_channel_id: int
    ) -> bool:
        """Reserve a one-use coupon while its purchase ticket is open."""
        async with self.sessions() as session:
            reaberto = await session.execute(
                update(StoreclubCouponUse)
                .where(
                    StoreclubCouponUse.guild_id == guild_id,
                    StoreclubCouponUse.user_id == user_id,
                    StoreclubCouponUse.coupon_code == code,
                    StoreclubCouponUse.status == "released",
                )
                .values(status="reserved", ticket_channel_id=ticket_channel_id)
            )
            if reaberto.rowcount == 1:
                await session.commit()
                return True

            uso = await session.scalar(
                select(StoreclubCouponUse).where(
                    StoreclubCouponUse.guild_id == guild_id,
                    StoreclubCouponUse.user_id == user_id,
                    StoreclubCouponUse.coupon_code == code,
                )
            )
            if uso is not None and uso.status in {"reserved", "redeemed"}:
                return False
            if uso is None:
                uso = StoreclubCouponUse(
                    guild_id=guild_id,
                    user_id=user_id,
                    coupon_code=code,
                    status="reserved",
                    ticket_channel_id=ticket_channel_id,
                )
                session.add(uso)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                return False
        return True

    async def confirm_storeclub_coupon(self, guild_id: int, user_id: int, code: str) -> bool:
        """Consume a reserved coupon after staff confirms the purchase."""
        async with self.sessions() as session:
            resultado = await session.execute(
                update(StoreclubCouponUse)
                .where(
                    StoreclubCouponUse.guild_id == guild_id,
                    StoreclubCouponUse.user_id == user_id,
                    StoreclubCouponUse.coupon_code == code,
                    StoreclubCouponUse.status == "reserved",
                )
                .values(status="redeemed")
            )
            await session.commit()
            return resultado.rowcount == 1

    async def release_storeclub_coupon(self, guild_id: int, user_id: int, code: str) -> bool:
        """Release a reserved coupon when its purchase request is cancelled."""
        async with self.sessions() as session:
            resultado = await session.execute(
                update(StoreclubCouponUse)
                .where(
                    StoreclubCouponUse.guild_id == guild_id,
                    StoreclubCouponUse.user_id == user_id,
                    StoreclubCouponUse.coupon_code == code,
                    StoreclubCouponUse.status == "reserved",
                )
                .values(status="released")
            )
            await session.commit()
            return resultado.rowcount == 1


def e_padrao_antigo(texto: str) -> bool:
    return sha256(texto.encode()).hexdigest() in PADROES_ANTIGOS


def normalize_database_url(url: str) -> str:
    """Accept Railway's standard PostgreSQL URL and SQLAlchemy async URLs."""
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgresql://")
    return url
