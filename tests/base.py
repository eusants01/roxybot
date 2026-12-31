"""Servidor simulado: usa o discord.py de verdade e troca só a rede."""

import asyncio
import json
import logging
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import discord

from roxybot.cogs import boasvindas, notificarbooster, saida, vantagensbooster
from roxybot.database import Database
from roxybot.equipe import CANAL_GERENCIA_ID, CRIADOR_ID
from roxybot.main import RoxyBot

CHAT = 10**17
IMPULSOS = notificarbooster.CANAL_IMPULSOS_ID
VANTAGENS = vantagensbooster.CANAL_BENEFICIOS_ID
GERENCIA = CANAL_GERENCIA_ID
# Cargo 2 é o da Roxy (administradora) e o 3 é o de moderação (Castigar membros).
CARGO_ROXY, CARGO_MOD = 2, 3
CANAIS = (CHAT, IMPULSOS, VANTAGENS, GERENCIA, boasvindas.CANAL_ID, saida.CANAL_ID)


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
            self.assertTrue(corpo["flags"] & (1 << 15), "toda mensagem precisa usar Componentes V2")
        return list(self.enviadas)
