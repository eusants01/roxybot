"""Exercita o discord.py 2.7 e o banco reais, substituindo só o transporte de rede."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

import discord
from base import CARGO_MOD, CHAT, CRIADOR_ID, NOVO, SOLICITAR, ServidorTest, usuario

from roxybot.cogs.suporte import Suporte
from roxybot.equipe import CANAL_SUPORTE_ID as PAINEL
from roxybot.models import Atendimento
from roxybot.suporte import cartoes as ui
from roxybot.suporte import mensagens as m
from roxybot.textos import conferir


class SuporteTest(ServidorTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.cog = self.bot.get_cog("Suporte")
        self.banco = self.cog.banco
        self.bot.http.delete_channel = AsyncMock()
        self.equipe = self.membro(22, "Bia", cargos=(CARGO_MOD,))
        self.outro = self.membro(23, "Léo")
        self.painel = self.servidor.get_channel(PAINEL)
        self.categoria = discord.CategoryChannel(
            state=self.bot._connection,
            guild=self.servidor,
            data={"id": "9000", "name": "Atendimento", "position": 2, "type": 4, "permission_overwrites": []},
        )
        self.servidor._add_channel(self.categoria)
        self.painel.category_id = self.categoria.id
        self.publicacao = (await self.usar("!painel-suporte"))[0]
        self.id_painel = (await self.banco.central(1)).mensagem_id
        self.enviadas.clear()

    def interacao(self, pessoa, canal=PAINEL, msg=None):
        i = self.clique(pessoa)
        i.channel_id = canal
        i.channel = self.servidor.get_channel(canal)
        i.message = Mock(id=msg or self.id_painel)
        i.client = self.bot
        return i

    async def abrir(self, categoria="suporte", quem=None, assunto="Dúvida", detalhes="Como funciona?"):
        i = self.interacao(quem or self.visitante)
        await self.cog.abrir(i, categoria, self.id_painel, assunto, detalhes)
        return i

    async def ticket(self, categoria="suporte"):
        return await self.banco.pendente(1, self.visitante.id, categoria)

    async def acao(self, acao, quem=None, ticket=None):
        t = ticket or await self.ticket()
        i = self.interacao(quem or self.dono, t.canal_id, t.mensagem_id)
        await self.cog.acao(i, acao, t.id)
        return i

    async def test_publicacao_exata_sem_parcerias_e_atualizacao(self):
        envio, canal, corpo, arquivos = self.publicacao
        self.assertEqual((envio, canal, arquivos), ("envia", 1588738566945513575, ["suporte_painel.png"]))
        self.assertTrue(corpo["flags"] & 32768)
        itens = corpo["components"][0]["components"]
        self.assertIn("attachment://suporte_painel.png", str(itens[0]))
        self.assertIn("✦", str(itens))
        self.assertNotIn("parceria", str(itens).lower())
        menu = itens[-1]["components"][0]
        self.assertEqual(menu["type"], 3)
        self.assertEqual([o["label"] for o in menu["options"]], ["Suporte", "Denúncias", "Pagamentos", "Outros"])
        self.assertEqual({o["value"] for o in menu["options"]}, set(m.CATEGORIAS))
        self.assertTrue(all(o["description"] and o["emoji"] for o in menu["options"]))
        self.assertEqual(len(await self.usar("!painel-suporte", canal=PAINEL)), 1)
        self.assertIn("edita", self.enviadas[0][0])
        self.assertEqual((await self.banco.central(1)).mensagem_id, self.id_painel)
        self.bot.http.delete_message.assert_awaited()
        await self.usar("!painel-parcerias")
        self.assertEqual(self.enviadas[0][1], SOLICITAR)
        self.assertIn("Solicitar", self.em(SOLICITAR)[0])
        self.assertEqual((await self.banco.central(1)).mensagem_id, self.id_painel)

    async def test_painel_apagado_e_recriado_sem_aceitar_menu_antigo(self):
        excluir = discord.NotFound(Mock(status=404, reason="sumiu"), "apagado")
        with patch.object(self.bot.http, "edit_message", AsyncMock(side_effect=excluir)):
            await self.usar("!painel-suporte")
        self.assertNotEqual((await self.banco.central(1)).mensagem_id, self.id_painel)
        self.assertIn("painel atual", self.dito(await self.abrir()))
        self.assertFalse(self.criados)

    async def test_quatro_formularios_e_canais_privados(self):
        for n, (chave, categoria) in enumerate(m.CATEGORIAS.items(), 1):
            i = self.interacao(self.visitante)
            await self.cog.escolher(i, chave)
            modal = i.response.send_modal.await_args.args[0]
            self.assertIn(categoria.nome, modal.title)
            self.assertEqual(len(modal.children), 2)
            modal.curto.component._value = "Assunto @everyone"
            modal.longo.component._value = "Amostra <@1234> <@&3> **A**"
            enviou = self.interacao(self.visitante)
            await modal.on_submit(enviou)
            t = await self.ticket(chave)
            self.assertIn(f"<#{t.canal_id}>", self.dito(enviou))
            self.assertTrue(enviou.followup.send.await_args.kwargs["ephemeral"])
            self.assertEqual(self.criados[-1]["parent_id"], 9000)
            self.assertEqual(self.criados[-1]["name"], f"{chave}-{n:04d}")
            self.assertNotIn("Amostra", self.criados[-1]["topic"])
            canal = self.servidor.get_channel(t.canal_id)
            self.assertIsInstance(canal, discord.TextChannel)
            for membro in (self.visitante, self.dono, self.servidor.me):
                self.assertTrue(canal.permissions_for(membro).view_channel)
            for membro in (self.equipe, self.outro, self.servidor.default_role):
                self.assertFalse(canal.permissions_for(membro).view_channel)
            _, destino, corpo, anexos = self.enviadas[-1]
            self.assertEqual((destino, anexos), (t.canal_id, ["suporte_ticket.png"]))
            self.assertTrue(corpo["flags"] & 32768)
            self.assertIsNone(corpo.get("content"))
            self.assertEqual(corpo["allowed_mentions"]["parse"], [])
            self.assertEqual(set(corpo["allowed_mentions"]["users"]), {self.visitante.id, CRIADOR_ID})
            itens = corpo["components"][0]["components"]
            for esperado in (
                "attachment://suporte_ticket.png",
                categoria.pergunta,
                categoria.detalhes,
                categoria.orientacao,
                "Amostra",
                "ROXY-",
                "Aguardando equipe",
                "Solicitante",
            ):
                self.assertIn(esperado, str(itens))
            self.assertNotIn("@everyone", str(itens))
            self.assertEqual(
                [c["label"] for c in itens[-1]["components"]], ["Assumir", "Chamar Equipe", "Fechar", "Gerenciar"]
            )
        self.assertEqual(len(self.criados), 4)

    async def test_duplo_clique_somente_um_e_exclusao_manual(self):
        await asyncio.gather(self.abrir(), self.abrir())
        self.assertEqual(len(self.criados), 1)
        i = self.interacao(self.visitante)
        await self.cog.escolher(i, "suporte")
        self.assertIn(f"<#{NOVO}>", self.dito(i))
        i.response.send_modal.assert_not_awaited()
        await self.cog.on_guild_channel_delete(self.servidor.get_channel(NOVO))
        self.assertIsNone(await self.ticket())
        await self.abrir()
        self.assertEqual(len(self.criados), 2)
        self.assertEqual((await self.ticket()).id, 2)

    async def test_editor_permissoes_equipe_e_acompanhamento(self):
        i = self.interacao(self.dono)
        await self.cog.configurar(i, "equipe")
        seletor = i.response.send_message.await_args.kwargs["view"].to_components()[-1]["components"][0]
        self.assertEqual(seletor["type"], 6)
        await self.cog.salvar_cargos(self.interacao(self.dono), [self.servidor.get_role(CARGO_MOD)])
        await self.abrir()
        canal = self.servidor.get_channel(NOVO)
        self.assertTrue(canal.permissions_for(self.equipe).view_channel)
        self.assertFalse(canal.permissions_for(self.outro).view_channel)
        self.assertEqual(self.enviadas[-1][2]["allowed_mentions"]["roles"], [CARGO_MOD])
        self.assertIn("assumiu", self.dito(await self.acao("assumir", self.equipe)))
        self.assertIn("Em atendimento", self.em(NOVO, "edita")[-1])
        self.assertIn("<@22>", self.em(NOVO, "edita")[-1])
        self.assertEqual(self.enviadas[-1][3], ["suporte_ticket.png"])
        self.assertEqual(self.enviadas[-1][2]["allowed_mentions"]["parse"], [])
        self.assertIn("já está", self.dito(await self.acao("assumir", self.dono)))
        self.assertIn("Baixar conversa", self.dito(await self.acao("gerenciar", self.equipe)))
        for acao, etapa in (("aguardar", "aguardando"), ("retomar", "atendendo"), ("liberar", "fila")):
            await self.acao(acao, self.equipe)
            self.assertEqual((await self.ticket()).etapa, etapa)
        self.assertIsNone((await self.ticket()).responsavel_id)

    async def test_negativas_e_mencoes_restritas(self):
        for cmd in ("!painel-suporte", "!editar-suporte"):
            self.assertIn("Gerenciar Servidor", str(await self.usar(cmd, self.visitante)))
        await self.cog.salvar_cargos(self.interacao(self.dono), [self.servidor.default_role])
        await self.cog.salvar_cargos(self.interacao(self.visitante), [self.servidor.get_role(CARGO_MOD)])
        self.assertEqual((await self.banco.central(1)).cargos, [])
        await self.abrir()
        for chave in ("assumir", "gerenciar", "fechar", "confirmar", "transcrever", "liberar", "atualizar"):
            self.assertIn("exclusivo", self.dito(await self.acao(chave, self.visitante)))
        self.assertIn("exclusivo", self.dito(await self.acao("chamar", self.outro)))
        self.assertIn("Chamei", self.dito(await self.acao("chamar", self.visitante)))
        self.assertEqual(self.enviadas[-1][2]["allowed_mentions"]["users"], [CRIADOR_ID])
        self.assertIn("Aguarde", self.dito(await self.acao("chamar", self.visitante)))
        adulterada = self.interacao(self.dono, CHAT)
        await self.cog.acao(adulterada, "confirmar", 1)
        self.bot.http.delete_channel.assert_not_awaited()

    async def test_editar_as_duas_mensagens_sem_reiniciar(self):
        editor = self.bot.get_cog("Editor")
        for acao, titulo in (("painel", m.PAINEL_TITULO), ("ticket", m.TICKET_TITULO)):
            i = self.interacao(self.dono)
            await self.cog.configurar(i, acao)
            self.assertIn("Editar", self.dito(i))
            await editor.formulario(i, f"suporte_{acao}")
            modal = i.response.send_modal.await_args.args[0]
            self.assertEqual(modal.partes["titulo"].default, titulo)
        await editor.salvar(self.interacao(self.dono), "suporte_painel", {"titulo": "## Novo painel ✧ {servidor}"})
        self.assertIn("Novo painel ✧ Connect Club", self.em(PAINEL, "edita")[-1])
        await editor.salvar(self.interacao(self.dono), "suporte_ticket", {"recado": "Hey, {usuario}!"})
        await self.abrir()
        self.assertIn("Hey,", self.em(NOVO)[-1])
        await editor.restaurar(self.interacao(self.dono), "suporte_ticket")
        await self.acao("atualizar")
        self.assertIn("Registrei seu atendimento", self.em(NOVO)[-1])

    async def test_fechamento_confirmado_e_arquivo_privado(self):
        await self.abrir()
        atual = await self.ticket()
        arquivo = await self.acao("transcrever")
        resposta = arquivo.followup.send.await_args.kwargs
        self.assertTrue(resposta["ephemeral"])
        self.assertTrue(resposta["file"].filename.endswith(".txt"))
        self.assertIn("Como funciona", resposta["file"].fp.getvalue().decode())
        i = await self.acao("fechar")
        self.assertIn("Encerrar e apagar canal", self.dito(i))
        self.bot.http.delete_channel.assert_not_awaited()
        confirmar = next(
            c
            for c in i.followup.send.await_args.kwargs["view"].walk_children()
            if isinstance(c, discord.ui.Button) and c.label.startswith("Encerrar")
        )
        await confirmar.callback(self.interacao(self.dono, NOVO))
        self.bot.http.delete_channel.assert_awaited_once()
        self.assertFalse(self.cog.e_ticket(NOVO))
        self.assertIsNone(await self.ticket())
        async with self.db.sessions() as sessao:
            self.assertEqual((await sessao.get(Atendimento, atual.id)).respostas, {})
        await self.abrir()
        self.assertEqual(len(self.criados), 2)

    async def test_falhas_de_abertura_e_fechamento(self):
        falha = discord.Forbidden(Mock(status=403, reason="permissão"), "acesso")
        with patch.object(self.bot.http, "send_message", AsyncMock(side_effect=falha)):
            self.assertIn("permissão", self.dito(await self.abrir()))
        self.bot.http.delete_channel.assert_awaited_once()
        self.assertIsNone(await self.ticket())
        await self.abrir()
        self.bot.http.delete_channel.side_effect = falha
        self.assertIn("permissão", self.dito(await self.acao("confirmar")))
        self.assertIsNotNone(await self.ticket())
        self.assertTrue(self.cog.e_ticket(NOVO + 1))

    async def test_persistencia_do_menu_e_botoes_com_dispatch_real(self):
        await self.abrir()
        ticket = await self.ticket()
        await self.bot.remove_cog("Suporte")
        novo = Suporte(self.bot, self.db)
        await self.bot.add_cog(novo)
        self.assertTrue(novo.e_ticket(ticket.canal_id))
        estado = self.bot._connection
        estado._view_store._views.clear()
        for canal, msg, chave, tipo, metodo, esperado in (
            (PAINEL, self.id_painel, ui.ID_MENU, 3, "escolher", ("pagamentos",)),
            (NOVO, ticket.mensagem_id, "roxy:suporte:assumir:1", 2, "acao", ("assumir", 1)),
        ):
            dados = {"id": "1", "application_id": "99", "type": 3, "token": "x", "version": 1, "guild_id": "1"}
            dados |= {
                "channel_id": str(canal),
                "channel": {"id": str(canal), "type": 0},
                "message": self.salvas[msg],
            }
            dados |= {
                "data": {"custom_id": chave, "component_type": tipo, "values": ["pagamentos"]},
                "locale": "pt-BR",
            }
            pessoa = {"user": usuario(6, "Ana"), "roles": [], "joined_at": None, "flags": 0, "permissions": "0"}
            dados |= {
                "member": pessoa,
                "entitlements": [],
                "authorizing_integration_owners": {},
                "attachment_size_limit": 1,
            }
            with patch.object(novo, metodo, AsyncMock()) as funcao:
                estado.parse_interaction_create(dados)
                await asyncio.sleep(0.05)
            funcao.assert_awaited_once()
            self.assertEqual(funcao.await_args.args[1:], esperado)

    async def test_privacidade_e_limites(self):
        await self.abrir("denuncias", assunto="*" * 100, detalhes="*" * 700)
        canal = self.servidor.get_channel(NOVO)
        self.assertIn("privado", self.bot.get_cog("Conversa")._por_que_nao(canal))
        marcador = self.bot.get_cog("Registro")
        marcador.canais[1] = CHAT
        msg = discord.Message(
            state=self.bot._connection, channel=canal, data=self._mensagem(NOVO, "sensível", self.visitante)
        )
        await marcador.on_message_delete(msg)
        await marcador.on_bulk_message_delete([msg])
        self.assertEqual(self.em(CHAT), [])
        itens = self.enviadas[-1][2]["components"][0]["components"]
        self.assertLess(sum(ui.tamanho(i.get("content", "")) for i in itens), 4000)
        self.assertLessEqual(len(itens), 10)
        for mensagem in (ui.PAINEL, ui.TICKET):
            conferir(mensagem, mensagem.originais)
