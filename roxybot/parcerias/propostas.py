"""Propostas de parceria no banco: dados, etapa e quem decidiu."""

import json
import time

from sqlalchemy import func, or_, select, update

from ..database import Database
from ..models import Parceria

# Etapas. Na triagem, a Roxy conversa; depois, a decisão é da equipe.
TRIAGEM, EQUIPE, APROVADA, RECUSADA, ENCERRADA = "triagem", "equipe", "aprovada", "recusada", "encerrada"
ETAPAS = {
    TRIAGEM: "🟣 Em triagem com a Roxy",
    EQUIPE: "🟡 Esperando a equipe",
    APROVADA: "🟢 Aprovada",
    RECUSADA: "🔴 Recusada",
    ENCERRADA: "⚫ Encerrada sem decisão",
}

# O que uma proposta completa precisa ter. A ordem é a das perguntas.
CAMPOS = {
    "comunidade": "Comunidade",
    "link": "Convite ou rede",
    "porte": "Porte informado",
    "proposta": "Proposta",
    "tema": "Tema e público",
    "responsavel": "Papel de quem pede",
    "oferece": "O que oferece",
    "espera": "O que espera",
    "requisitos": "Aceita os requisitos",
    "observacao": "Observação",
}
ESSENCIAIS = ("tema", "responsavel", "oferece", "espera", "requisitos")


def dados_de(parceria: Parceria) -> dict[str, str]:
    return json.loads(parceria.dados)


def faltando(dados: dict[str, str]) -> list[str]:
    return [campo for campo in ESSENCIAIS if not dados.get(campo)]


class Propostas:
    def __init__(self, database: Database) -> None:
        self.sessions = database.sessions

    async def abrir(self, servidor: int, canal: int, pessoa: int, dados: dict[str, str]) -> Parceria:
        agora = int(time.time())
        parceria = Parceria(
            guild_id=servidor, channel_id=canal, user_id=pessoa, dados=json.dumps(dados, ensure_ascii=False),
            etapa=TRIAGEM, aberta=True, verificacao="", dossie="", respostas=0, avisos=0, criado_em=agora, ativo_em=agora,
        )
        async with self.sessions() as sessao:
            sessao.add(parceria)
            await sessao.commit()
        return parceria

    async def buscar(self, id_: int) -> Parceria | None:
        async with self.sessions() as sessao:
            return await sessao.get(Parceria, id_)

    async def do_canal(self, canal: int) -> Parceria | None:
        async with self.sessions() as sessao:
            return await sessao.scalar(select(Parceria).where(Parceria.channel_id == canal, Parceria.aberta.is_(True)))

    async def da_pessoa(self, servidor: int, pessoa: int) -> Parceria | None:
        async with self.sessions() as sessao:
            return await sessao.scalar(
                select(Parceria)
                .where(Parceria.guild_id == servidor, Parceria.user_id == pessoa, Parceria.aberta.is_(True))
                .limit(1)
            )

    async def abertas(self, servidor: int | None = None) -> list[Parceria]:
        consulta = select(Parceria).where(Parceria.aberta.is_(True)).order_by(Parceria.id)
        if servidor is not None:
            consulta = consulta.where(Parceria.guild_id == servidor)
        async with self.sessions() as sessao:
            return list(await sessao.scalars(consulta))

    async def anteriores(self, parceria: Parceria) -> list[Parceria]:
        """Propostas antigas da mesma pessoa ou da mesma comunidade."""
        mesma = [Parceria.user_id == parceria.user_id]
        if parceria.convite_servidor is not None:
            mesma.append(Parceria.convite_servidor == parceria.convite_servidor)
        async with self.sessions() as sessao:
            return list(
                await sessao.scalars(
                    select(Parceria)
                    .where(Parceria.guild_id == parceria.guild_id, Parceria.id < parceria.id, or_(*mesma))
                    .order_by(Parceria.id.desc())
                    .limit(5)
                )
            )

    async def contar(self, servidor: int, desde: int) -> dict[str, int]:
        async with self.sessions() as sessao:
            linhas = await sessao.execute(
                select(Parceria.etapa, func.count())
                .where(Parceria.guild_id == servidor, Parceria.criado_em >= desde)
                .group_by(Parceria.etapa)
            )
            return {etapa: total for etapa, total in linhas}

    async def atualizar(self, id_: int, **valores) -> None:
        async with self.sessions() as sessao:
            await sessao.execute(update(Parceria).where(Parceria.id == id_).values(**valores))
            await sessao.commit()

    async def anotar(self, id_: int, campo: str, valor: str) -> dict[str, str]:
        """Grava um dado sem perder o que outra mensagem acabou de gravar."""
        async with self.sessions() as sessao:
            parceria = await sessao.get(Parceria, id_, with_for_update=True)
            dados = dados_de(parceria) | {campo: valor}
            parceria.dados = json.dumps(dados, ensure_ascii=False)
            await sessao.commit()
            return dados

    async def avancar(self, id_: int, de: tuple[str, ...], **valores) -> bool:
        """Muda de etapa uma única vez, mesmo com dois cliques ao mesmo tempo."""
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(Parceria)
                .where(Parceria.id == id_, Parceria.etapa.in_(de), Parceria.aberta.is_(True))
                .values(ativo_em=int(time.time()), avisos=0, **valores)
            )
            await sessao.commit()
            return resultado.rowcount == 1

    async def fechar(self, id_: int) -> bool:
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(Parceria).where(Parceria.id == id_, Parceria.aberta.is_(True)).values(aberta=False)
            )
            await sessao.commit()
            return resultado.rowcount == 1
