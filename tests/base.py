"""Servidor simulado: usa o discord.py de verdade e troca só a rede."""

import asyncio
import json
import logging
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
import httpx2 as httpx
from openai import AsyncOpenAI

from roxybot.cogs import boasvindas, conversa, notificarbooster, parcerias, saida, vantagensbooster
from roxybot.database import Database
from roxybot.equipe import (
    CANAL_AVALIACOES_ID,
    CANAL_COMPROVANTES_ID,
    CANAL_GERENCIA_ID,
    CANAL_LOJA_ID,
    CANAL_PARCEIROS_ID,
    CANAL_PARCERIAS_INFO_ID,
    CANAL_PARCERIAS_PEDIR_ID,
    CANAL_PARCERIAS_SOLICITACOES_ID,
    CANAL_PARCERIAS_TEXTOS_ID,
    CANAL_PROMOCOES_ID,
    CANAL_SUPORTE_ID,
    CANAL_VENDAS_ID,
    CRIADOR_ID,
)
from roxybot.loja.equipe import CARGO_CHEFE_VENDAS_ID, CARGO_VENDEDOR_ID
from roxybot.main import RoxyBot

CHAT = 10**17
IMPULSOS = notificarbooster.CANAL_IMPULSOS_ID
VANTAGENS = vantagensbooster.CANAL_BENEFICIOS_ID
GERENCIA = CANAL_GERENCIA_ID
# Cargo 2 é o da Roxy (administradora) e o 3 é o de moderação (Castigar membros).
CARGO_ROXY, CARGO_MOD = 2, 3
# Canais que a Roxy cria durante o teste.
NOVO = 10**17 + 900_000
INFORMACOES, SOLICITAR, PARCEIROS = CANAL_PARCERIAS_INFO_ID, CANAL_PARCERIAS_PEDIR_ID, CANAL_PARCEIROS_ID
SOLICITACOES, TEXTOS = CANAL_PARCERIAS_SOLICITACOES_ID, CANAL_PARCERIAS_TEXTOS_ID
VENDAS, LOJA, PROMOCOES, AVALIACOES = CANAL_VENDAS_ID, CANAL_LOJA_ID, CANAL_PROMOCOES_ID, CANAL_AVALIACOES_ID
COMPROVANTES = CANAL_COMPROVANTES_ID
CANAIS = (
    CHAT, IMPULSOS, VANTAGENS, GERENCIA, INFORMACOES, SOLICITAR, PARCEIROS, SOLICITACOES, TEXTOS, VENDAS, LOJA, PROMOCOES, AVALIACOES,
    COMPROVANTES, boasvindas.CANAL_ID, saida.CANAL_ID, CANAL_SUPORTE_ID,
)


def usuario(id_, nome):
    return {"id": str(id_), "username": nome, "discriminator": "0", "avatar": None}


class ServidorTest(IsolatedAsyncioTestCase):
    chave = ""

    async def asyncSetUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.db = Database("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(self.db.close)
        await self.db.initialize()
        self.bot = await self.enterAsyncContext(RoxyBot(self.db, "!", self.chave))
        await self.bot.setup_hook()

        self.enviadas, self.salvas, self.ultimo_id = [], {}, CHAT
        self.bot.http.send_message = self._enviar
        self.bot.http.edit_message = self._editar
        self.bot.http.get_message = self._buscar
        self.bot.http.logs_from = self._historico
        self.bot.http.edit_channel_permissions = AsyncMock()
        self.bot.http.delete_message = AsyncMock()
        self.bot.http.create_channel = self._criar_canal
        self.criados = []
        busca = patch.object(discord.Guild, "query_members", AsyncMock(return_value=[]))
        busca.start()
        self.addCleanup(busca.stop)

        estado = self.bot._connection
        estado.user = discord.ClientUser(state=estado, data=usuario(99, "Roxy"))
        cargo = {"id": "1", "name": "@everyone", "permissions": "0", "position": 0, "color": 0}
        cargo |= {"colors": {"primary_color": 0}, "hoist": False, "managed": False, "mentionable": False}
        cargos = [
            cargo,
            cargo | {"id": str(CARGO_ROXY), "name": "Roxy", "permissions": "8", "position": 9},
            cargo | {"id": str(CARGO_MOD), "name": "Mod", "permissions": str(1 << 40), "position": 5},
            cargo | {"id": str(CARGO_VENDEDOR_ID), "name": "Vendedor", "position": 3, "mentionable": True},
            cargo | {"id": str(CARGO_CHEFE_VENDAS_ID), "name": "Chefe de Vendas", "position": 4, "mentionable": True},
        ]
        canais = [
            {"id": str(c), "type": 0, "name": "canal", "position": 0, "permission_overwrites": []}
            for c in CANAIS
        ]
        dados = {"id": "1", "name": "Connect Club", "owner_id": str(CRIADOR_ID), "member_count": 3}
        dados |= {"roles": cargos, "channels": canais, "members": [], "emojis": [], "features": []}
        self.servidor = discord.Guild(data=dados, state=estado)
        estado._add_guild(self.servidor)
        self.membro(99, "Roxy", cargos=(CARGO_ROXY,))
        self.dono = self.membro(CRIADOR_ID, "Sants")
        self.visitante = self.membro(6, "Ana")

    async def _criar_canal(self, servidor, tipo, *, reason=None, **opcoes):
        dados = {"id": str(NOVO + len(self.criados)), "type": 0, "name": opcoes["name"], "position": 1}
        dados |= {"permission_overwrites": opcoes["permission_overwrites"]}
        self.criados.append(opcoes)
        self.servidor._add_channel(discord.TextChannel(state=self.bot._connection, guild=self.servidor, data=dados))
        return dados

    def clique(self, quem):
        interacao = Mock(user=quem, guild=self.servidor)
        feito = []
        interacao.response = Mock(send_message=AsyncMock(), send_modal=AsyncMock(), is_done=lambda: bool(feito))
        interacao.response.defer = AsyncMock(side_effect=lambda **_: feito.append(1))
        interacao.followup.send = AsyncMock()
        return interacao

    def dito(self, interacao):
        """O que só a pessoa que clicou viu."""
        chamadas = [*interacao.response.send_message.await_args_list, *interacao.followup.send.await_args_list]
        return " ".join(str(c.kwargs["view"].to_components()) for c in chamadas)

    def em(self, canal, acao=None):
        return [str(corpo["components"]) for a, c, corpo, _ in self.enviadas if c == canal and acao in (None, a)]

    def membro(self, id_, nome, impulso=None, cargos=()):
        dados = {"user": usuario(id_, nome), "roles": [str(cargo) for cargo in cargos], "joined_at": None, "flags": 0}
        membro = discord.Member(
            data=dados | {"premium_since": impulso}, guild=self.servidor, state=self.bot._connection
        )
        self.servidor._add_member(membro)
        return membro

    def _mensagem(self, canal, conteudo, autor):
        self.ultimo_id += 1
        dados = {"id": str(self.ultimo_id), "channel_id": str(canal), "content": conteudo}
        dados |= {"author": usuario(autor.id, autor.name), "type": 0, "timestamp": "2026-12-31T00:00:00+00:00"}
        dados |= {"edited_timestamp": None, "tts": False, "mention_everyone": False, "pinned": False}
        dados |= dict.fromkeys(("mentions", "mention_roles", "attachments", "embeds", "components"), [])
        self.salvas[self.ultimo_id] = dados
        return dados

    def _anotar(self, acao, canal, params):
        corpo = params.payload or json.loads(params.multipart[0]["value"])
        self.enviadas.append((acao, canal, corpo, [a.filename for a in params.files or []]))

    async def _enviar(self, canal, *, params):
        self._anotar("envia", canal, params)
        dados = self._mensagem(canal, "", self.servidor.me)
        dados |= {"components": self.enviadas[-1][2].get("components", []), "flags": 1 << 15}
        return dados

    async def _editar(self, canal, id_, *, params):
        self._anotar("edita", canal, params)
        return self.salvas[int(id_)]

    async def _buscar(self, canal, id_):
        if int(id_) not in self.salvas:
            raise discord.NotFound(Mock(status=404, reason="x"), "x")
        return self.salvas[int(id_)]

    async def _historico(self, canal, limit, before=None, after=None, around=None):
        mensagens = [m for m in self.salvas.values() if m["channel_id"] == str(canal) and (not before or int(m["id"]) < before)]
        mensagens = [m for m in mensagens if not after or int(m["id"]) > after]
        return sorted(mensagens, key=lambda m: int(m["id"]), reverse=True)[:limit]

    async def usar(self, texto, autor=None, espera=False, canal=CHAT):
        """Devolve o que a Roxy enviou ao receber o texto no chat."""
        if not espera:
            for comando in self.bot.commands:
                comando._buckets._cache.clear()
        self.enviadas.clear()
        autor = autor or self.dono
        mensagem = discord.Message(
            state=self.bot._connection,
            channel=self.servidor.get_channel(canal),
            data=self._mensagem(canal, texto, autor),
        )
        mensagem.author = autor
        await self.bot.process_commands(mensagem)
        await asyncio.sleep(0.05)
        for _, _, corpo, _ in self.enviadas:
            # Enquete é a exceção: o Discord não aceita as duas coisas na mesma mensagem.
            self.assertTrue("poll" in corpo or corpo["flags"] & (1 << 15), "toda mensagem precisa usar Componentes V2")
        return list(self.enviadas)


USO = {
    "input_tokens": 5000, "output_tokens": 100, "total_tokens": 5100,
    "input_tokens_details": {"cached_tokens": 4000, "cache_write_tokens": 0},
    "output_tokens_details": {"reasoning_tokens": 0},
}


def fala(texto):
    parte = {"type": "output_text", "text": texto, "annotations": []}
    return {"type": "message", "id": "m1", "role": "assistant", "status": "completed", "content": [parte]}


def chamada(nome, **dados):
    item = {"type": "function_call", "id": "f1", "call_id": "c1", "name": nome, "status": "completed"}
    return item | {"arguments": json.dumps(dados)}


def erro(status, codigo, texto="erro sk-segredo"):
    return httpx.Response(status, json={"error": {"code": codigo, "message": texto, "type": "x"}})


class ServidorComIATest(ServidorTest):
    """O SDK oficial da OpenAI com um servidor falso, que confere os pedidos e responde."""

    chave = "sk-teste"

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.cog = self.bot.get_cog("Conversa")
        self.memoria = self.cog.memoria
        self.pedidos, self.respostas = [], []
        transporte = httpx.MockTransport(self._openai)
        self.cog.cerebro.cliente = AsyncOpenAI(
            api_key="sk-teste", max_retries=0, http_client=httpx.AsyncClient(transport=transporte)
        )
        for modulo in (conversa, parcerias):
            espera = patch.object(modulo, "JUNTAR", 0)
            espera.start()
            self.addCleanup(espera.stop)
        self.bot.http.send_typing = AsyncMock()
        self.bot.http.add_reaction = AsyncMock()
        self.gerente = self.membro(8, "Bia")

    def _openai(self, pedido):
        corpo = json.loads(pedido.content)
        self.pedidos.append(corpo)
        resposta = self.respostas.pop(0)
        if isinstance(resposta, httpx.Response):
            return resposta
        itens = [fala(resposta)] if isinstance(resposta, str) else resposta
        dados = {"id": "r1", "object": "response", "created_at": 0, "model": corpo["model"], "status": "completed"}
        dados |= {"output": itens, "usage": USO, "tools": [], "tool_choice": "auto", "parallel_tool_calls": True}
        return httpx.Response(200, json=dados)
