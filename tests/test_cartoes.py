"""Valida os eventos com banco em memória e envio simulado, sem token."""

import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

import discord

from roxybot.cogs import boasvindas, saida
from roxybot.cogs.setup import SetupCommands
from roxybot.database import Database


class CartoesTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(self.db.close)
        await self.db.initialize()
        self.entrada = boasvindas.BoasVindas(self.db)
        self.saida = saida.Saida(self.db)
        self.servidor = Mock(spec=discord.Guild, id=100, member_count=37)
        self.servidor.name = "Connect Club"
        self.membro = Mock(
            spec=discord.Member,
            id=200,
            guild=self.servidor,
            mention="<@200>",
            display_name="Ana_01",
        )
        self.membro.display_avatar.url = "https://cdn.discordapp.com/embed/avatars/1.png"
        self.canais = {
            id_: Mock(
                spec=discord.TextChannel,
                id=id_,
                mention=f"<#{id_}>",
                jump_url=f"https://discord.com/channels/100/{id_}",
            )
            for id_ in (
                boasvindas.CANAL_ID,
                saida.CANAL_ID,
                *(canal for canal, *_ in boasvindas.DESTAQUES),
            )
        }
        self.servidor.get_channel.side_effect = self.canais.get
        self.servidor.get_channel_or_thread.side_effect = self.canais.get

    def mensagem(self, destino):
        """Usa a serialização real do discord.py, inclusive os anexos e a flag V2."""
        envio = self.canais[destino].send.await_args
        self.assertFalse(envio.args)
        with discord.http.handle_message_parameters(**envio.kwargs) as dados:
            corpo = json.loads(dados.multipart[0]["value"]) if dados.multipart else dados.payload
        self.assertTrue(corpo["flags"] & (1 << 15))
        self.assertNotIn("embeds", corpo)
        self.assertNotIn("content", corpo)
        self.assertEqual(corpo["allowed_mentions"]["parse"], [])
        itens = corpo["components"][0]["components"]
        anexo = corpo["attachments"][0]["filename"]
        self.assertEqual(itens[0]["items"][0]["media"]["url"], f"attachment://{anexo}")
        self.assertEqual(itens[1]["accessory"]["type"], discord.ComponentType.thumbnail.value)
        return corpo, itens

    async def test_entrada_e_saida(self):
        await self.entrada.on_member_join(self.membro)
        corpo, itens = self.mensagem(boasvindas.CANAL_ID)
        self.assertEqual(corpo["allowed_mentions"]["users"], [200])
        self.assertIn("<@200>", str(itens))
        self.assertEqual([i["type"] for i in itens], [12, 9, 14, 9, 9])
        for secao, id_ in zip(itens[3:], (canal for canal, *_ in boasvindas.DESTAQUES)):
            self.assertIn(f"<#{id_}>", secao["components"][0]["content"])
            self.assertEqual(secao["accessory"]["style"], discord.ButtonStyle.link.value)
            self.assertEqual(secao["accessory"]["url"], f"https://discord.com/channels/100/{id_}")

        await self.saida.on_member_remove(self.membro)
        corpo, itens = self.mensagem(saida.CANAL_ID)
        self.assertNotIn("users", corpo["allowed_mentions"])
        self.assertEqual([i["type"] for i in itens], [12, 9])
        self.assertIn(r"Ana\_01", itens[1]["components"][1]["content"])
        self.assertNotIn("<@200>", str(itens))
        self.assertEqual(await self.db.event_counts(100), (1, 1))

    async def test_sem_canais_de_destaque_nao_sobra_divisoria(self):
        self.servidor.get_channel.side_effect = lambda _: None
        await self.entrada.enviar(self.membro)
        _, itens = self.mensagem(boasvindas.CANAL_ID)
        self.assertEqual([i["type"] for i in itens], [12, 9])

    async def test_textos_antigos_continuam_valendo(self):
        await self.db.update_settings(
            100, welcome_template="Olá, {user}! Somos {member_count}.", leave_template="Até!"
        )
        await self.db.initialize()
        await self.entrada.enviar(self.membro)
        _, itens = self.mensagem(boasvindas.CANAL_ID)
        self.assertIn("Olá, <@200>! Somos 37.", str(itens))
        self.assertEqual(len(itens[3:]), 2)
        self.assertEqual((await self.db.get_settings(100)).welcome_template, "")
        self.servidor.emojis = ()
        self.servidor.channels = []
        ctx = Mock(guild=self.servidor, send=AsyncMock(), clean_prefix="!")
        setup = SetupCommands(self.db, self.entrada, self.saida)
        await setup.editar_texto_boasvindas.callback(setup, ctx, texto="padrão")
        self.assertTrue(ctx.send.await_args.kwargs["view"].has_components_v2())
        await self.db.initialize()  # Nem reiniciando o texto antigo volta.
        textos = self.db.textos
        self.assertEqual(textos.de(100, boasvindas.TEXTOS), boasvindas.TEXTOS.originais)
        self.assertEqual(textos.de(100, saida.TEXTOS)["mensagem"], "Até!")
