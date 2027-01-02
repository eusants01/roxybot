"""Resumo do servidor para a gerência: toda segunda-feira às 10h ou quando pedirem."""

import logging
import time
from datetime import datetime

import discord
from discord.ext import commands, tasks

from ..database import Database
from ..equipe import CANAL_GERENCIA_ID, exigir_gerencia
from ..ia.ferramentas import FUSO
from ..ia.memoria import Memoria
from ..loja.banco import Loja
from ..moderacao.casos import DIA, MEDIDAS, Casos
from ..parcerias.propostas import APROVADA, Propostas
from ..utils.componentes import criar_aviso, responder

log = logging.getLogger(__name__)
SEGUNDA, HORA = 0, 10


class Relatorio(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self.memoria = Memoria(database)
        self.casos = Casos(database)
        self.propostas = Propostas(database)
        self.loja = Loja(database)

    async def cog_load(self) -> None:
        self.semanal.start()

    async def cog_unload(self) -> None:
        self.semanal.cancel()

    async def texto(self, servidor: discord.Guild, dias: int) -> str:
        agora = time.time()
        entradas, saidas = await self.database.event_counts(servidor.id, datetime.fromtimestamp(agora - dias * DIA, FUSO))
        antes = await self.database.event_counts(servidor.id, datetime.fromtimestamp(agora - 2 * dias * DIA, FUSO))
        entradas_antes, saidas_antes = antes[0] - entradas, antes[1] - saidas
        medidas = await self.casos.contar(servidor.id, int(agora - dias * DIA))
        novos = [m for m in servidor.premium_subscribers if m.premium_since.timestamp() >= agora - dias * DIA]
        parcerias = await self.propostas.contar(servidor.id, int(agora - dias * DIA))
        # Só as quantidades: os valores ficam com a chefia de vendas, em !vendas.
        loja = await self.loja.resumo(servidor.id, dias)
        linhas = [
            f"**Membros:** {servidor.member_count}",
            f"**Entraram:** {entradas} • **Saíram:** {saidas} • **Saldo:** {entradas - saidas:+d}",
        ]
        if entradas_antes or saidas_antes:
            linhas.append(f"-# Período anterior: {entradas_antes} entradas e {saidas_antes} saídas")
        linhas += [
            f"**Impulsos:** {servidor.premium_subscription_count} (nível {servidor.premium_tier}), "
            f"{len(novos)} booster(s) novo(s)",
            "**Moderação:** " + (", ".join(f"{MEDIDAS[m].nome.lower()}: {n}" for m, n in medidas.items()) or "nenhuma medida"),
            f"**Parcerias:** {sum(parcerias.values())} proposta(s), {parcerias.get(APROVADA, 0)} aprovada(s), "
            f"{len(await self.propostas.abertas(servidor.id))} em aberto",
            f"**Storeclub:** {loja.vendas} venda(s), {loja.cancelados} cancelado(s), {loja.abertos} em aberto",
            f"**Pedidos esperando decisão:** {len(await self.casos.pendentes(servidor.id))}",
        ]
        return "\n".join(linhas)

    @tasks.loop(minutes=15)
    async def semanal(self) -> None:
        agora = datetime.now(FUSO)
        canal = self.bot.get_channel(CANAL_GERENCIA_ID)
        if agora.weekday() != SEGUNDA or agora.hour < HORA or canal is None:
            return
        hoje = f"{agora:%Y-%m-%d}"
        try:
            if (await self.memoria.ajustes(canal.guild.id)).get("relatorio_dia") == hoje:
                return
            # Marca antes de enviar: melhor perder um relatório que repetir a cada 15 minutos.
            await self.memoria.ajustar(canal.guild.id, relatorio_dia=hoje)
            await canal.send(view=criar_aviso(await self.texto(canal.guild, 7), titulo="📊 Como foi a semana"))
        except Exception:
            log.exception("Falha no relatório semanal")

    @semanal.before_loop
    async def _aguardar(self) -> None:
        await self.bot.wait_until_ready()

    @commands.command(name="relatorio")
    @commands.check(exigir_gerencia)
    async def relatorio(self, ctx: commands.Context, dias: commands.Range[int, 1, 90] = 7) -> None:
        """Movimento, impulsos e moderação dos últimos dias."""
        await responder(ctx, await self.texto(ctx.guild, dias), titulo=f"📊 Últimos {dias} dias")
