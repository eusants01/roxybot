"""Persistência da central nas mesmas sessões PostgreSQL/SQLite do restante do bot."""

import time

from sqlalchemy import select, update

from ..database import Database
from ..models import Atendimento, CentralSuporte


class BancoSuporte:
    def __init__(self, database: Database):
        self.sessoes = database.sessions

    async def central(self, guild_id: int) -> CentralSuporte:
        async with self.sessoes() as s:
            atual = await s.get(CentralSuporte, guild_id)
            return atual or CentralSuporte(guild_id=guild_id, cargos=[])

    async def configurar(self, guild_id: int, **valores) -> None:
        async with self.sessoes.begin() as s:
            atual = await s.get(CentralSuporte, guild_id)
            if atual is None:
                atual = CentralSuporte(guild_id=guild_id)
                s.add(atual)
            for campo, valor in valores.items():
                setattr(atual, campo, valor)

    async def pendente(self, servidor: int, usuario: int, categoria: str) -> Atendimento | None:
        async with self.sessoes() as s:
            return await s.scalar(
                select(Atendimento).filter_by(
                    guild_id=servidor,
                    usuario_id=usuario,
                    categoria=categoria,
                    ativo=True,
                )
            )

    async def do_canal(self, canal: int) -> Atendimento | None:
        async with self.sessoes() as s:
            return await s.scalar(select(Atendimento).filter_by(canal_id=canal, ativo=True))

    async def reservar(
        self, servidor: int, usuario: int, categoria: str, cargos: list[int], respostas: dict[str, str]
    ) -> Atendimento:
        async with self.sessoes.begin() as s:
            ticket = Atendimento(
                guild_id=servidor,
                usuario_id=usuario,
                categoria=categoria,
                cargos=cargos,
                respostas=respostas,
                criado_em=int(time.time()),
            )
            s.add(ticket)
        return ticket

    async def vincular(self, ticket: Atendimento, **valores) -> None:
        async with self.sessoes.begin() as s:
            await s.execute(update(Atendimento).filter_by(id=ticket.id, ativo=True).values(**valores))
        for campo, valor in valores.items():
            setattr(ticket, campo, valor)

    async def encerrar(self, *, numero: int | None = None, canal: int | None = None) -> None:
        if numero is None and canal is None:
            raise ValueError("Informe o protocolo ou o canal.")
        chave = Atendimento.id == numero if numero is not None else Atendimento.canal_id == canal
        async with self.sessoes.begin() as s:
            await s.execute(
                update(Atendimento)
                .where(chave, Atendimento.ativo.is_(True))
                .values(
                    ativo=None,
                    etapa="encerrado",
                    respostas={},
                )
            )

    async def canais(self) -> set[int]:
        async with self.sessoes() as s:
            registros = await s.scalars(
                select(Atendimento.canal_id).where(
                    Atendimento.ativo.is_(True),
                    Atendimento.canal_id.is_not(None),
                )
            )
            return set(registros)
