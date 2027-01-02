"""O !editar de ponta a ponta: lista, prévia, formulário, conferência e publicação."""

from unittest.mock import AsyncMock, Mock, patch

import discord
from base import CARGO_MOD, CHAT, LOJA, SOLICITAR, ServidorTest

from roxybot.cogs import boasvindas, notificarbooster, parcerias, saida, storeclub, vantagensbooster
from roxybot.ia import conhecimento
from roxybot.textos import Textos, conferir, de_editar, para_editar

CHAVES = {
    "boasvindas", "saida", "vantagens", "mural", "impulso", "parcerias", "storeclub", "suporte_painel", "suporte_ticket",
}


class EditorTest(ServidorTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.editor = self.bot.get_cog("Editor")

    async def salvar(self, chave, quem=None, **valores):
        i = self.clique(quem or self.dono)
        await self.editor.salvar(i, chave, valores)
        return self.dito(i)

    def botoes(self, i):
        view = i.followup.send.await_args.kwargs["view"]
        return {b.label: b for b in view.walk_children() if isinstance(b, discord.ui.Button)}

    async def test_lista_so_para_a_gestao(self):
        corpo = (await self.usar("!editar"))[0][2]
        menu = next(linha["components"][0] for linha in corpo["components"][0]["components"] if linha["type"] == 1)
        self.assertEqual({opcao["value"] for opcao in menu["options"]}, CHAVES)
        self.assertIn("Gerenciar Servidor", str(await self.usar("!editar", self.visitante)))
        moderador = self.membro(41, "Mia", cargos=(CARGO_MOD,))
        for pessoa in (self.visitante, moderador):
            i = self.clique(pessoa)
            await self.editor.abrir(i, "saida")
            await self.editor.formulario(i, "saida")
            await self.editor.salvar(i, "saida", {"titulo": "## Invadi"})
            await self.editor.restaurar(i, "saida")
            i.response.send_modal.assert_not_awaited()
            self.assertEqual(self.dito(i).count("Gerenciar Servidor"), 4)
        self.assertEqual(self.db.textos.de(1, saida.TEXTOS), saida.TEXTOS.originais)

    async def test_toda_mensagem_abre_com_previa_e_cabe_no_formulario(self):
        for chave, item in self.editor.editaveis().items():
            with self.subTest(chave):
                conferir(item.mensagem, item.mensagem.originais)
                i = self.clique(self.dono)
                await self.editor.abrir(i, chave)
                # Nada de "Comprar" ou "Solicitar" na prévia; os links das boas-vindas podem ficar.
                self.assertEqual({nome for nome, botao in self.botoes(i).items() if not botao.url}, {"Editar"})
                self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
                self.assertNotIn("{", "".join(
                    t.content for t in i.followup.send.await_args.kwargs["view"].walk_children()
                    if isinstance(t, discord.ui.TextDisplay)
                ))
                await self.editor.formulario(i, chave)
                modal = i.response.send_modal.await_args.args[0].to_dict()
                self.assertLessEqual(len(modal["title"]), 45)
                self.assertTrue(1 <= len(modal["components"]) <= 5)
                for rotulo in modal["components"]:
                    campo = rotulo["component"]
                    self.assertLessEqual(len(rotulo["label"]), 45)
                    self.assertLessEqual(len(rotulo.get("description") or ""), 100)
                    self.assertLessEqual(len(campo.get("value") or ""), campo["max_length"])
                    self.assertFalse(campo["required"])

    async def test_salvar_sem_mudar_nada_nao_marca_como_editada(self):
        for chave, item in self.editor.editaveis().items():
            i = self.clique(self.dono)
            await self.editor.formulario(i, chave)
            modal = i.response.send_modal.await_args.args[0]
            await self.editor.salvar(i, chave, {c: parte.default or "" for c, parte in modal.partes.items()})
            self.assertFalse(self.db.textos.foi_editada(1, item.mensagem), chave)

    async def test_paineis_publicados_mudam_na_hora(self):
        for comando, chave, canal in (
            ("!painel-parcerias", "parcerias", SOLICITAR),
            ("!painel-storeclub", "storeclub", LOJA),
            ("!painel-vantagens", "vantagens", vantagensbooster.CANAL_BENEFICIOS_ID),
        ):
            with self.subTest(chave):
                self.assertIn("para publicar", await self.salvar(chave, titulo="## Antes"))
                await self.usar(comando)
                self.assertIn("## Antes", self.em(canal)[-1])
                self.assertIn("atualizad", await self.salvar(chave, titulo="## Agora ✦", extra="Promoção!"))
                self.assertIn("## Agora ✦", self.em(canal, "edita")[-1])
                self.assertIn("Promoção!", self.em(canal, "edita")[-1])
                i = self.clique(self.dono)
                await self.editor.restaurar(i, chave)
                self.assertNotIn("Agora", self.em(canal, "edita")[-1])
                self.assertNotIn("Voltar ao original", self.botoes(i))
        await self.salvar("parcerias", botao="Quero ser parceiro")
        self.assertIn("Quero ser parceiro", self.em(SOLICITAR, "edita")[-1])
        self.assertIn("já foi atualizado", await self.salvar("mural", texto="## Mural novo"))
        self.assertIn("Mural novo", self.em(notificarbooster.CANAL_IMPULSOS_ID)[-1])

    async def test_mensagens_de_membro_usam_o_texto_novo(self):
        await self.salvar("boasvindas", titulo="## Oi, {user_name}", mensagem="Entre, {user}!")
        await self.bot.get_cog("BoasVindas").enviar(self.visitante)
        self.assertIn("## Oi, Ana", self.em(boasvindas.CANAL_ID)[-1])
        self.assertIn("Entre, <@6>!", self.em(boasvindas.CANAL_ID)[-1])
        await self.salvar("impulso", mensagem="Valeu, {user}! {quando}")
        cartao = notificarbooster.criar_notificacao_impulso(
            self.visitante, textos=self.db.textos.de(1, notificarbooster.TEXTOS_IMPULSO)
        )
        self.assertRegex(str(cartao.to_components()), r"Valeu, <@6>! <t:\d+:R>")

    async def test_erro_nao_perde_o_que_foi_digitado(self):
        digitado = {"titulo": "## Oi {errado}", "mensagem": "texto longo que deu trabalho"}
        i = self.clique(self.dono)
        await self.editor.salvar(i, "saida", digitado)
        self.assertIn("{errado}", self.dito(i))
        self.assertFalse(self.db.textos.foi_editada(1, saida.TEXTOS))
        de_novo = self.clique(self.dono)
        await self.botoes(i)["Corrigir"].callback(de_novo)
        modal = de_novo.response.send_modal.await_args.args[0]
        self.assertEqual({c: parte.default for c, parte in modal.partes.items()}, digitado)
        self.assertIn("não pode ficar escondido", await self.salvar("saida", titulo="-"))

    async def test_esconder_uma_parte_continua_escondida(self):
        await self.salvar("storeclub", nota="-")
        textos = self.db.textos.de(1, storeclub.TEXTOS)
        self.assertEqual(textos["nota"], "")
        self.assertNotIn("Cada cupom", str(storeclub.painel_da_loja(None, textos=textos).to_components()))
        i = self.clique(self.dono)
        await self.editor.formulario(i, "storeclub")
        partes = i.response.send_modal.await_args.args[0].partes
        self.assertEqual((partes["nota"].default, partes["extra"].default), ("-", None))

    async def test_falha_ao_publicar_ou_mostrar_nao_perde_o_texto(self):
        await self.usar("!painel-storeclub")
        recusa = discord.HTTPException(Mock(status=400, reason="x"), "emoji inválido")
        with patch.object(storeclub.Storeclub, "publicar_vitrine", AsyncMock(side_effect=recusa)):
            self.assertIn("confira minhas permissões", await self.salvar("storeclub", titulo="## Salvo"))
        self.assertEqual(self.db.textos.de(1, storeclub.TEXTOS)["titulo"], "## Salvo")
        i = self.clique(self.dono)
        i.followup.send = AsyncMock(side_effect=[recusa, None])
        await self.editor.abrir(i, "storeclub")
        self.assertEqual(set(self.botoes(i)), {"Editar", "Voltar ao original"})

    async def test_reiniciar_mantem_e_a_roxy_sabe_das_vantagens(self):
        await self.salvar("vantagens", booster="Ganha um **bolo**.")
        textos = Textos(self.db.sessions)
        await textos.carregar()
        editadas = textos.de(1, vantagensbooster.TEXTOS)
        self.assertEqual(editadas["booster"], "Ganha um **bolo**.")
        self.assertIn("bolo", conhecimento.montar(self.servidor, [], vantagens=editadas))

    async def test_nomes_no_lugar_dos_codigos(self):
        self.servidor.get_channel(CHAT).name = "bate-papo"
        self.assertEqual(para_editar(self.servidor, f"Vem pro <#{CHAT}>!"), "Vem pro #bate-papo!")
        self.assertEqual(de_editar(self.servidor, "## Título\n#bate-papo"), f"## Título\n<#{CHAT}>")
        repetido = f"<#{SOLICITAR}>"  # Vários canais se chamam "canal": fica o código, sem trocar de canal.
        self.assertEqual(de_editar(self.servidor, para_editar(self.servidor, repetido)), repetido)

    async def test_limite_da_mensagem(self):
        textos = {c: "a" * 1500 for c in ("titulo", "vantagens", "como")}
        with self.assertRaisesRegex(ValueError, "3600"):
            conferir(parcerias.TEXTOS, textos)
