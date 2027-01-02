"""Exercita a manutenção da call e a rotação sem conectar ao Discord."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
from discord.ext import commands

from roxybot.cogs.presenca import FRASES, Presenca
from roxybot.ia.memoria import Memoria
from roxybot.loja.banco import Loja
from roxybot.main import RoxyBot
from roxybot.parcerias.propostas import Propostas
from roxybot.suporte.banco import BancoSuporte


class PresencaTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = Mock(spec=commands.Bot)
        self.bot.is_ready.return_value = True
        self.cog = Presenca(self.bot)
        servidor = Mock(spec=discord.Guild, unavailable=False, voice_client=None)
        self.canal = Mock(spec=discord.VoiceChannel, id=1588289940846940270, guild=servidor)
        self.canal.permissions_for.return_value = discord.Permissions(
            view_channel=True, connect=True
        )
        self.bot.get_channel.return_value = self.canal

    async def test_entrada_e_queda(self):
        await self.cog.manter_voz()
        self.bot.get_channel.assert_called_with(1588289940846940270)
        self.canal.connect.assert_awaited_once_with(
            timeout=20, reconnect=True, self_deaf=True, self_mute=True
        )
        voz = Mock(spec=discord.VoiceClient, channel=self.canal)
        voz.is_connected.return_value = True
        self.canal.guild.voice_client = voz
        await self.cog.manter_voz()
        self.canal.connect.assert_awaited_once()
        voz.move_to.assert_not_awaited()

        voz.channel = Mock(id=222)
        await self.cog.manter_voz()
        voz.move_to.assert_awaited_once_with(self.canal, timeout=20)
        self.canal.guild.change_voice_state.assert_awaited_once_with(
            channel=self.canal, self_deaf=True, self_mute=True
        )
        self.canal.guild.voice_client = None
        await self.cog.manter_voz()
        self.assertEqual(self.canal.connect.await_count, 2)

    async def test_sessao_travada(self):
        voz = Mock(spec=discord.VoiceClient)
        voz.is_connected.return_value = False
        self.canal.guild.voice_client = voz
        await self.cog.manter_voz()
        voz.disconnect.assert_not_awaited()
        await self.cog.manter_voz()
        voz.disconnect.assert_awaited_once_with(force=True)
        self.canal.connect.assert_awaited_once()

    async def test_voz_sem_permissao_e_falha_transitoria(self):
        with self.assertLogs("roxybot.cogs.presenca", level="WARNING"):
            self.canal.permissions_for.return_value.connect = False
            await self.cog.manter_voz()
            self.canal.connect.assert_not_awaited()
            self.canal.permissions_for.return_value.connect = True
            self.canal.connect.side_effect = [TimeoutError(), Mock()]
            await self.cog.manter_voz()
            await self.cog.alternar_status()
            await self.cog.manter_voz()
        self.bot.change_presence.assert_awaited_once()
        self.assertEqual(self.canal.connect.await_count, 2)

    async def test_status_da_a_volta(self):
        self.bot.is_ready.return_value = False
        await self.cog.alternar_status()
        self.bot.change_presence.assert_not_awaited()
        self.bot.is_ready.return_value = True
        for frase in (*FRASES, FRASES[0]):
            await self.cog.alternar_status()
            argumentos = self.bot.change_presence.await_args.kwargs
            self.assertIs(argumentos["status"], discord.Status.online)
            atividade = argumentos["activity"].to_dict()
            self.assertEqual(atividade["type"], discord.ActivityType.custom.value)
            self.assertEqual(atividade["state"], frase)

    async def test_inicializacao_e_encerramento(self):
        abertas = patch.object(Propostas, "abertas", AsyncMock(return_value=[]))
        abertas.start()
        self.addCleanup(abertas.stop)
        pedidos = patch.object(Loja, "em_andamento", AsyncMock(return_value=[]))
        pedidos.start()
        self.addCleanup(pedidos.stop)
        canais = patch.object(Memoria, "canais_publicos", AsyncMock(return_value={}))
        canais.start()
        self.addCleanup(canais.stop)
        tickets = patch.object(BancoSuporte, "canais", AsyncMock(return_value=set()))
        tickets.start()
        self.addCleanup(tickets.stop)
        async with RoxyBot(Mock(), "!") as bot:
            await bot.setup_hook()
            self.assertTrue(bot.intents.voice_states)
            self.assertIsNotNone(bot.get_cog("Suporte"))
            cog = bot.get_cog("Presenca")
            self.assertTrue(cog.manter_voz.is_running())
            self.assertTrue(cog.alternar_status.is_running())
            self.assertEqual(cog.manter_voz.seconds, 30)
            self.assertEqual(cog.alternar_status.seconds, 60)
        self.assertFalse(cog.manter_voz.is_running())
        self.assertFalse(cog.alternar_status.is_running())
