"""Enquetes pelo comando, pelo formulário e pela conversa."""

from unittest.mock import AsyncMock, Mock

import discord
from base import CARGO_MOD, CHAT, GERENCIA, SOLICITAR, ServidorComIATest, ServidorTest, chamada

from roxybot.cogs import enquetes
from roxybot.cogs.enquetes import achar_canal, montar, separar_emoji

DIGITADO = {"pergunta": "Qual evento?", "opcoes": ["🎮 Jogos", "🎤 Karaokê", ""], "horas": 72, "varias": True}


class EnquetesTest(ServidorTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.cog = self.bot.get_cog("Enquetes")

    def publicadas(self):
        return [(canal, corpo["poll"]) for _, canal, corpo, _ in self.enviadas if "poll" in corpo]

    async def test_atalho_publica_na_hora(self):
        await self.usar("!enquete Pizza ou lanche? | 🍕 Pizza | Lanche")
        ((canal, enquete),) = self.publicadas()
        self.assertEqual(canal, CHAT)
        self.assertEqual(enquete["question"]["text"], "Pizza ou lanche?")
        self.assertEqual((enquete["duration"], enquete["allow_multiselect"]), (24, False))
        opcoes = [resposta["poll_media"] for resposta in enquete["answers"]]
        self.assertEqual([opcao["text"] for opcao in opcoes], ["Pizza", "Lanche"])
        self.assertEqual(opcoes[0]["emoji"]["name"], "🍕")
        self.assertIn("2 a 10", str(await self.usar("!enquete Só a pergunta")))
        self.assertEqual(self.publicadas(), [])

    async def test_formulario_em_outro_canal(self):
        envio = (await self.usar("!enquete"))[0][2]
        self.assertIn("Criar enquete", str(envio))
        modal = enquetes.Formulario(self.cog, self.servidor.get_channel(CHAT), DIGITADO).to_dict()
        self.assertEqual(len(modal["components"]), 5)
        i = self.clique(self.dono)
        await self.cog.receber(i, SOLICITAR, DIGITADO)
        ((canal, enquete),) = self.publicadas()
        self.assertEqual((canal, enquete["duration"], enquete["allow_multiselect"]), (SOLICITAR, 72, True))
        self.assertEqual(len(enquete["answers"]), 2)
        self.assertIn("Enquete publicada", self.dito(i))

    async def test_membro_comum_nao_cria_nem_encerra(self):
        for comando in ("!enquete A? | b | c", "!enquete", "!encerrar-enquete"):
            self.assertIn("Gerenciar", str(await self.usar(comando, self.visitante)))
            self.assertEqual(self.publicadas(), [])
        i = self.clique(self.visitante)
        await self.cog.receber(i, CHAT, DIGITADO)
        self.assertIn("Gerenciar mensagens", self.dito(i))
        self.assertEqual(self.publicadas(), [])

    async def test_erro_guarda_o_que_foi_digitado(self):
        i = self.clique(self.dono)
        await self.cog.receber(i, CHAT, DIGITADO | {"opcoes": ["Uma", "uma"]})
        self.assertIn("repetida", self.dito(i))
        botao = next(b for b in i.followup.send.await_args.kwargs["view"].walk_children() if isinstance(b, discord.ui.Button))
        i.channel = self.servidor.get_channel(CHAT)
        await botao.callback(i)
        modal = i.response.send_modal.await_args.args[0]
        self.assertEqual((modal.pergunta.default, modal.opcoes.default), ("Qual evento?", "Uma\numa"))

    async def test_emoji_recusado_vai_para_o_texto(self):
        original, recusa = self.bot.http.send_message, discord.HTTPException(Mock(status=400, reason="x"), "emoji")
        tentativas = iter([recusa])

        async def enviar(canal, *, params):
            if erro := next(tentativas, None):
                raise erro
            return await original(canal, params=params)

        self.bot.http.send_message = enviar
        await self.usar("!enquete Cor? | 🟣 Roxo | Azul")
        ((_, enquete),) = self.publicadas()
        self.assertEqual(enquete["answers"][0]["poll_media"], {"text": "🟣 Roxo"})

    async def test_encerrar_a_ultima(self):
        self.assertIn("Não achei", str(await self.usar("!encerrar-enquete")))
        minha = Mock(author=self.servidor.me, poll=Mock(is_finalised=lambda: False), end_poll=AsyncMock())
        self.cog._achar = AsyncMock(return_value=minha)
        self.assertIn("encerrada", str(await self.usar("!encerrar-enquete")))
        minha.end_poll.assert_awaited_once()

    def test_limites_e_emojis(self):
        for pergunta, opcoes, horas in (
            ("", ["a", "b"], 1), ("x" * 301, ["a", "b"], 1), ("x", ["a"], 1), ("x", list("abcdefghijk"), 1),
            ("x", ["a", "b" * 56], 1), ("x", ["a", "b"], 0), ("x", ["a", "b"], 769),
        ):
            with self.assertRaises(ValueError):
                montar(Mock(emojis=()), pergunta, opcoes, horas, False)
        self.assertEqual(separar_emoji("<a:oi:123456789012345678> Oi"), ("<a:oi:123456789012345678>", "Oi"))
        self.assertEqual(separar_emoji("1️⃣ Um"), ("1️⃣", "Um"))
        for sem in ("✦ Enfeite", "Pizza grande", "🍕", "É assim"):
            self.assertEqual(separar_emoji(sem), (None, sem))


class EnquetePelaConversaTest(ServidorComIATest):
    async def pedir(self, quem, **dados):
        pedido = {"pergunta": "Bora jogar?", "opcoes": ["🎮 Sim", "Não"], "horas": 24, "varias": False, "canal": None} | dados
        self.respostas += [[chamada("criar_enquete", **pedido)], "Feito!"]
        self.enviadas.clear()
        texto = "Roxy, faz uma enquete se a galera quer jogar"
        mensagem = discord.Message(
            state=self.bot._connection, channel=self.servidor.get_channel(GERENCIA), data=self._mensagem(GERENCIA, texto, quem)
        )
        mensagem.author = quem
        await self.cog.on_message(mensagem)
        resultado = next(item["output"] for item in self.pedidos[-1]["input"] if item.get("type") == "function_call_output")
        return [(canal, corpo["poll"]) for _, canal, corpo, _ in self.enviadas if "poll" in corpo], resultado

    async def test_roxy_cria_com_a_permissao_de_quem_pediu(self):
        self.servidor.get_channel(CHAT).name = "bate-papo"
        self.assertEqual(achar_canal(self.servidor, "#bate-papo").id, CHAT)
        publicadas, resultado = await self.pedir(self.dono, canal="bate-papo")
        self.assertEqual([canal for canal, _ in publicadas], [CHAT])
        self.assertIn("publicada", resultado)
        moderador = self.membro(41, "Mia", cargos=(CARGO_MOD,))
        publicadas, resultado = await self.pedir(moderador, canal="bate-papo")
        self.assertEqual(publicadas, [])
        self.assertIn("Recusado", resultado)
        publicadas, resultado = await self.pedir(self.dono, canal="não-existe")
        self.assertEqual(publicadas, [])
        self.assertIn("Não encontrei", resultado)
