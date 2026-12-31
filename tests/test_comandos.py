"""Executa os comandos pelo discord.py de verdade; só a rede é simulada."""

import asyncio
import json
import logging
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import discord

from roxybot.cogs import boasvindas, notificarbooster, saida, vantagensbooster
from roxybot.database import Database
from roxybot.main import RoxyBot
from roxybot.utils.paineis_booster import BANNER_BOOSTERS

CHAT = 10**17
IMPULSOS = notificarbooster.CANAL_IMPULSOS_ID
VANTAGENS = vantagensbooster.CANAL_BENEFICIOS_ID
CANAIS = (CHAT, IMPULSOS, VANTAGENS, boasvindas.CANAL_ID, saida.CANAL_ID)


def usuario(id_, nome):
    return {"id": str(id_), "username": nome, "discriminator": "0", "avatar": None}


class ComandosTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.db = Database("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(self.db.close)
        await self.db.initialize()
        self.bot = await self.enterAsyncContext(RoxyBot(self.db, "!"))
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
        canais = [
            {"id": str(c), "type": 0, "name": "canal", "position": 0, "permission_overwrites": []}
            for c in CANAIS
        ]
        dados = {"id": "1", "name": "Connect Club", "owner_id": "5", "member_count": 3}
        dados |= {"roles": [cargo], "channels": canais, "members": [], "emojis": [], "features": []}
        self.servidor = discord.Guild(data=dados, state=estado)
        estado._add_guild(self.servidor)
        self.membro(99, "Roxy")
        self.dono = self.membro(5, "Sants")
        self.visitante = self.membro(6, "Ana")

    def membro(self, id_, nome, impulso=None):
        dados = {"user": usuario(id_, nome), "roles": [], "joined_at": None, "flags": 0}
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
        return self._mensagem(canal, "", self.servidor.me)

    async def _editar(self, canal, id_, *, params):
        self._anotar("edita", canal, params)
        return self.salvas[int(id_)]

    async def _buscar(self, canal, id_):
        if int(id_) not in self.salvas:
            raise discord.NotFound(Mock(status=404, reason="x"), "x")
        return self.salvas[int(id_)]

    async def usar(self, texto, autor=None, espera=False):
        """Devolve o que a Roxy enviou ao receber o texto no chat."""
        if not espera:
            for comando in self.bot.commands:
                comando._buckets._cache.clear()
        self.enviadas.clear()
        autor = autor or self.dono
        mensagem = discord.Message(
            state=self.bot._connection,
            channel=self.servidor.get_channel(CHAT),
            data=self._mensagem(CHAT, texto, autor),
        )
        mensagem.author = autor
        await self.bot.process_commands(mensagem)
        await asyncio.sleep(0.05)
        for _, _, corpo, _ in self.enviadas:
            self.assertTrue(corpo["flags"] & (1 << 15), "toda mensagem precisa usar Componentes V2")
        return list(self.enviadas)

    async def test_todo_comando_responde(self):
        exemplos = {
            "configurar-boasvindas": f"<#{boasvindas.CANAL_ID}>",
            "configurar-saida": f"<#{saida.CANAL_ID}>",
            "texto-boasvindas": "Oi, {user}",
            "texto-saida": "padrão",
        }
        for comando in self.bot.commands:
            with self.subTest(comando.name):
                envios = await self.usar(f"!{comando.name} {exemplos.get(comando.name, '')}")
                self.assertEqual(envios[-1][1], CHAT)
                self.assertNotIn("deu errado", str(envios[-1][2]))
                self.assertNotIn("Não consegui", str(envios[-1][2]))

    async def test_painel_tem_um_comando_e_nao_duplica(self):
        paineis = [c.name for c in self.bot.commands if "painel" in c.name]
        self.assertEqual(paineis, ["painel-vantagens"])
        for esperado in ("envia", "edita"):
            acao, canal, _, anexos = (await self.usar("!painel-vantagens"))[0]
            self.assertEqual((acao, canal, anexos), (esperado, VANTAGENS, ["boosters.jpg"]))
        self.salvas.clear()
        self.assertEqual((await self.usar("!painel-vantagens"))[0][0], "envia")

    async def test_impulso_avisa_uma_vez_com_banner(self):
        antes = self.membro(7, "Bia")
        depois = self.membro(7, "Bia", "2026-12-31T00:00:00+00:00")
        cog = self.bot.get_cog("NotificarBooster")
        await cog.on_member_update(antes, depois)
        await cog.on_member_update(depois, depois)
        self.assertEqual([(c, a) for _, c, _, a in self.enviadas], [(IMPULSOS, ["boosters.jpg"])])

    async def test_erros_sempre_tem_resposta(self):
        casos = (
            ("!painel-vantagens", self.visitante, "Gerenciar Servidor"),
            ("!configurar-saida", None, "Faltou"),
            ("!configurar-saida nada", None, "Não encontrei esse canal"),
            ("!teste-booster ninguém", None, "Não encontrei esse membro"),
            ("!painel-vantagem", None, "!painel-vantagens"),
        )
        for texto, autor, trecho in casos:
            with self.subTest(texto):
                envios = await self.usar(texto, autor)
                self.assertEqual(len(envios), 1)
                self.assertIn(trecho, str(envios[0][2]))
        self.assertEqual(await self.usar("!play música"), [])
        await self.usar("!painel-vantagens")
        self.assertIn("Aguarde", str((await self.usar("!painel-vantagens", espera=True))[0][2]))

    def test_banners_existem(self):
        for banner in (boasvindas.BANNER, saida.BANNER, BANNER_BOOSTERS):
            self.assertTrue(banner.is_file(), banner)
