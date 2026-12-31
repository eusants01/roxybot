"""Casos de moderação: tipos de medida e histórico no banco."""

import time
from dataclasses import dataclass

from sqlalchemy import func, select, update

from ..database import Database
from ..models import ModCaso

DIA = 24 * 3600
VALIDADE_PEDIDO = 7 * DIA
MAX_CASTIGO = 28 * 24 * 60  # minutos; é o limite do Discord


@dataclass(frozen=True, slots=True)
class Medida:
    nome: str
    icone: str
    # Permissão do Discord que a pessoa e a Roxy precisam ter.
    permissao: str


MEDIDAS = {
    "advertir": Medida("Advertência", "⚠️", "moderate_members"),
    "castigar": Medida("Castigo", "🔇", "moderate_members"),
    "liberar": Medida("Fim do castigo", "🔊", "moderate_members"),
    "expulsar": Medida("Expulsão", "👢", "kick_members"),
    "banir": Medida("Banimento", "🔨", "ban_members"),
    "desbanir": Medida("Desbanimento", "🕊️", "ban_members"),
}

PENDENTE, DECIDINDO, APLICADO, RECUSADO, FALHOU = "pendente", "decidindo", "aplicado", "recusado", "falhou"


def duracao(minutos: int) -> str:
    """90 vira "1 h 30 min"."""
    dias, resto = divmod(minutos, 1440)
    horas, minutos = divmod(resto, 60)
    partes = [f"{dias} dia{'s' if dias > 1 else ''}" if dias else "", f"{horas} h" if horas else "", f"{minutos} min" if minutos else ""]
    return " ".join(filter(None, partes)) or "0 min"


class Casos:
    def __init__(self, database: Database) -> None:
        self.sessions = database.sessions

    async def abrir(
        self, *, servidor: int, alvo: int, nome: str, medida: str, motivo: str, minutos: int, pedido_por: int,
        situacao: str = PENDENTE,
    ) -> ModCaso:
        agora = int(time.time())
        caso = ModCaso(
            guild_id=servidor, user_id=alvo, nome=nome[:100], medida=medida, motivo=motivo[:500], minutos=minutos,
            pedido_por=pedido_por, situacao=situacao, criado_em=agora,
        )
        async with self.sessions() as sessao:
            sessao.add(caso)
            await sessao.commit()
        return caso

    async def buscar(self, id_: int) -> ModCaso | None:
        async with self.sessions() as sessao:
            return await sessao.get(ModCaso, id_)

    async def assumir(self, id_: int, quem: int) -> bool:
        """Reserva a decisão. Dois cliques ao mesmo tempo: só o primeiro vale."""
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(ModCaso)
                .where(ModCaso.id == id_, ModCaso.situacao == PENDENTE)
                .values(situacao=DECIDINDO, decidido_por=quem, decidido_em=int(time.time()))
            )
            await sessao.commit()
            return resultado.rowcount == 1

    async def concluir(self, id_: int, situacao: str) -> None:
        async with self.sessions() as sessao:
            await sessao.execute(update(ModCaso).where(ModCaso.id == id_).values(situacao=situacao))
            await sessao.commit()

    async def historico(self, servidor: int, alvo: int, limite: int = 10) -> list[ModCaso]:
        async with self.sessions() as sessao:
            casos = await sessao.scalars(
                select(ModCaso)
                .where(ModCaso.guild_id == servidor, ModCaso.user_id == alvo, ModCaso.situacao == APLICADO)
                .order_by(ModCaso.id.desc())
                .limit(limite)
            )
            return list(casos)

    async def pendentes(self, servidor: int) -> list[ModCaso]:
        async with self.sessions() as sessao:
            casos = await sessao.scalars(
                select(ModCaso)
                .where(
                    ModCaso.guild_id == servidor,
                    ModCaso.situacao == PENDENTE,
                    ModCaso.criado_em > int(time.time()) - VALIDADE_PEDIDO,
                )
                .order_by(ModCaso.id)
                .limit(20)
            )
            return list(casos)

    async def contar(self, servidor: int, desde: int) -> dict[str, int]:
        """Medidas aplicadas desde uma data, por tipo."""
        async with self.sessions() as sessao:
            linhas = await sessao.execute(
                select(ModCaso.medida, func.count())
                .where(ModCaso.guild_id == servidor, ModCaso.situacao == APLICADO, ModCaso.criado_em >= desde)
                .group_by(ModCaso.medida)
            )
            return {medida: total for medida, total in linhas}


def resumo(caso: ModCaso) -> str:
    """Uma linha: "#12 Castigo de 1 h em 31/12/2026: flood"."""
    medida = MEDIDAS[caso.medida]
    tempo = f" de {duracao(caso.minutos)}" if caso.medida == "castigar" else ""
    return f"#{caso.id} {medida.nome}{tempo}, <t:{caso.criado_em}:d>: {caso.motivo}"
