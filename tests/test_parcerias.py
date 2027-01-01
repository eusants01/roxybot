"""Atendimento de parcerias, do painel à decisão da equipe."""

import asyncio
import json
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
from base import CHAT, GERENCIA, INFORMACOES, SOLICITACOES, SOLICITAR, ServidorComIATest, chamada, erro
from sqlalchemy.exc import OperationalError

from roxybot.cogs import parcerias
from roxybot.equipe import CHEFES
from roxybot.ia.cerebro import MODELO, MODELO_ABERTO
from roxybot.parcerias.cartoes import cartao_equipe
from roxybot.parcerias.convites import numero, verificar
from roxybot.parcerias.propostas import APROVADA, ENCERRADA, EQUIPE, RECUSADA, TRIAGEM, dados_de

TICKET = 10**17 + 900_000
DADOS = {
    "comunidade": "Clube dos *Gamers*", "link": "https://discord.gg/gamers", "porte": "2 mil",
    "proposta": "Divulgação mútua e campeonatos juntos todo mês.",
}
LEITURA = json.dumps({
    "resumo": "Querem campeonatos mensais.", "favor": ["Ideia concreta"], "atencao": ["Porte divergente"],
    "perguntas": ["Quem organiza?"], "leitura": "Combina com o clube.",
})


def convite(id_=10**18, membros=300, expira=None):
    guild = SimpleNamespace(id=id_, name="Clube dos Gamers")
    return SimpleNamespace(guild=guild, approximate_member_count=membros, approximate_presence_count=40, expires_at=expira)


class ParceriasTest(ServidorComIATest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.parcerias = self.bot.get_cog("Parcerias")
        self.propostas = self.parcerias.propostas
        self.visitante = self.membro(77, "Lia")
        self.equipe = self.membro(78, "Ney")
        self.equipe._roles = self.dono._roles
        self.bot.http.edit_channel_permissions = AsyncMock()
        self.criados = []
        self.bot.http.create_channel = self._criar_canal
        convites = patch.object(self.bot, "fetch_invite", AsyncMock(return_value=convite()))
        self.convites = convites.start()
        self.addCleanup(convites.stop)
        gestao = patch.object(parcerias, "e_equipe", lambda p: p.id in CHEFES or p.id == self.equipe.id)
        gestao.start()
        self.addCleanup(gestao.stop)

    async def _criar_canal(self, servidor, tipo, *, reason=None, **opcoes):
        dados = {"id": str(TICKET + len(self.criados)), "type": 0, "name": opcoes["name"], "position": 1}
        dados |= {"permission_overwrites": opcoes["permission_overwrites"]}
        self.criados.append(opcoes)
        self.servidor._add_channel(discord.TextChannel(state=self.bot._connection, guild=self.servidor, data=dados))
        return dados

    def clique(self, quem):
        interacao = Mock(user=quem, guild=self.servidor, channel=self.servidor.get_channel(SOLICITAR))
        feito = []
        interacao.response = Mock(send_message=AsyncMock(), send_modal=AsyncMock(), is_done=lambda: bool(feito))
        interacao.response.defer = AsyncMock(side_effect=lambda **_: feito.append(1))
        interacao.followup.send = AsyncMock()
        return interacao

    def dito(self, interacao):
        """O que só a pessoa que clicou viu."""
        chamadas = [*interacao.response.send_message.await_args_list, *interacao.followup.send.await_args_list]
        return " ".join(str(c.kwargs["view"].to_components()) for c in chamadas)

    async def abrir(self, *respostas, quem=None, dados=DADOS):
        self.respostas = list(respostas)
        interacao = self.clique(quem or self.visitante)
        await self.parcerias.abrir_ticket(interacao, dict(dados))
        await asyncio.gather(*self.parcerias._tarefas)
        return interacao

    async def escrever(self, texto, *respostas, autor=None):
        self.respostas = list(respostas)
        self.pedidos.clear()
        self.enviadas.clear()
        autor = autor or self.visitante
        mensagem = discord.Message(
            state=self.bot._connection, channel=self.servidor.get_channel(TICKET), data=self._mensagem(TICKET, texto, autor)
        )
        mensagem.author = autor
        await self.parcerias.on_message(mensagem)
        self.assertEqual(self.respostas, [])

    def em(self, canal, acao=None):
        return [str(corpo["components"]) for a, c, corpo, _ in self.enviadas if c == canal and acao in (None, a)]

    async def test_painel_sai_mesmo_sem_o_banner(self):
        envios = await self.usar("!painel-parcerias")
        self.assertEqual((envios[0][1], envios[0][3]), (SOLICITAR, ["parcerias.png"]))
        self.assertIn("roxy:parceria:abrir:0", str(envios[0][2]))
        self.salvas.clear()
        with patch.object(parcerias, "BANNER", parcerias.PASTA_BANNERS / "sumiu.png"):
            envios = await self.usar("!painel-parcerias")
        self.assertEqual((envios[0][1], envios[0][3]), (SOLICITAR, []))
        self.assertIn("git add -A", str(envios[1][2]))

    async def test_abre_ticket_confere_convite_e_avisa_a_gerencia(self):
        interacao = await self.abrir("Oi, Lia! Quem organiza os campeonatos?")
        self.assertIn(f"<#{TICKET}>", self.dito(interacao))
        self.assertIn("Quem organiza", self.em(TICKET)[1])
        cartao = self.em(SOLICITACOES)[0]
        for trecho in ("300 membros", "Foram informados 2000", "roxy:parceria:aprovar:1", r"Clube dos \\*Gamers\\*"):
            self.assertIn(trecho, cartao)
        self.assertEqual(self.em(GERENCIA), [])
        # O visitante não vê a conferência interna.
        self.assertNotIn("Foram informados", "".join(self.em(TICKET)))
        negados = {o["id"]: int(o["deny"]) for o in self.criados[0]["permission_overwrites"]}
        self.assertTrue(negados[1] & discord.Permissions(view_channel=True).value)
        # Só um atendimento aberto por pessoa.
        self.assertIn("já tem um atendimento", self.dito(await self.abrir()))
        self.assertEqual(len(self.criados), 1)

    async def test_ticket_leva_o_banner_e_libera_os_emojis(self):
        await self.abrir("Oi!")
        cartao = next(envio for envio in self.enviadas if envio[1] == TICKET)
        self.assertEqual(cartao[3], ["parcerias.png"])
        self.assertIn("<a:lucidanimed:1588288345748938935>", str(cartao[2]))
        externos = discord.Permissions(external_emojis=True).value
        liberados = {o["id"]: int(o["allow"]) & externos for o in self.criados[0]["permission_overwrites"]}
        self.assertTrue(liberados[self.servidor.me.id])
        self.assertFalse(liberados[self.visitante.id])
        # Sem a permissão no cargo, tenta no canal; se o Discord recusar, o ticket abre do mesmo jeito.
        canal = self.servidor.get_channel(TICKET)
        self.bot.http.edit_channel_permissions.side_effect = discord.Forbidden(Mock(status=403, reason="x"), "x")
        with patch.object(discord.TextChannel, "permissions_for", return_value=discord.Permissions.none()):
            await self.parcerias._liberar_emojis(canal)
        self.assertTrue(int(self.bot.http.edit_channel_permissions.await_args.args[2]) & externos)

    async def test_roxy_ve_a_proposta_a_conversa_e_o_canal_oficial(self):
        self._mensagem(INFORMACOES, "Parceiros divulgam no primeiro sábado do mês.", self.dono)
        await self.abrir("Oi!")
        await self.escrever("Sou a dona do servidor", "Boa!")
        pedido = self.pedidos[0]
        self.assertEqual(pedido["model"], MODELO_ABERTO)
        self.assertIn("primeiro sábado do mês", pedido["input"][1]["content"][0]["text"])
        corpo = json.dumps(pedido["input"][1:], ensure_ascii=False)
        for trecho in ("[Visitante] Lia: Sou a dona", "campeonatos juntos", "Ainda falta: tema, responsavel"):
            self.assertIn(trecho, corpo)

    async def test_anota_conclui_e_entrega_com_leitura(self):
        await self.abrir("Oi!")
        itens = [chamada("anotar", campo="responsavel", valor="Dona do servidor")]
        conclui = [chamada("concluir_triagem", pendencias="não leu os requisitos")]
        await self.escrever("sou a dona", itens, conclui, "Prontinho, a equipe responde aqui.", LEITURA)
        self.assertEqual(self.pedidos[-1]["model"], MODELO)
        parceria = await self.propostas.buscar(1)
        self.assertEqual(parceria.etapa, EQUIPE)
        self.assertEqual(dados_de(parceria)["responsavel"], "Dona do servidor")
        final = self.em(SOLICITACOES, "edita")[-1]
        for trecho in ("Dona do servidor", "Leitura da Roxy", "Porte divergente", "não leu os requisitos"):
            self.assertIn(trecho, final)
        self.assertNotIn("Leitura da Roxy", "".join(self.em(TICKET)))
        avisos = [corpo for _, canal, corpo, _ in self.enviadas if canal == SOLICITACOES and "pronta para decisão" in str(corpo)]
        self.assertCountEqual(avisos[0]["allowed_mentions"]["users"], list(CHEFES))

    async def test_link_novo_e_conferido_na_hora(self):
        self.convites.side_effect = discord.NotFound(Mock(status=404, reason="x"), "x")
        await self.abrir("O convite não abriu, manda outro?")
        self.assertIn("o convite enviado não funciona", str(self.pedidos[0]["input"]))
        self.convites.side_effect = None
        await self.escrever("https://discord.gg/novo", [chamada("anotar", campo="link", valor="https://discord.gg/novo")], "Agora foi!")
        self.assertIn("funciona e não expira", self.pedidos[1]["input"][-1]["output"])
        self.assertIn("300 membros", (await self.propostas.buscar(1)).verificacao)

    async def test_roxy_sai_de_cena_quando_a_equipe_assume(self):
        await self.abrir("Oi!")
        await self.escrever("Oi, Lia, sou da equipe!", autor=self.equipe)
        self.assertEqual((await self.propostas.buscar(1)).assumida_por, self.equipe.id)
        await self.escrever("Oi, Ney!")
        self.assertEqual(self.pedidos, [])
        await self.escrever("Roxy, resume pra mim?", "Ela quer campeonatos.", autor=self.equipe)
        self.assertIn("campeonatos", self.em(TICKET)[0])
        await self.escrever("oi, sou curioso", autor=self.membro(90, "Intruso"))
        self.assertEqual(self.pedidos, [])

    async def test_decisao_e_so_da_equipe_e_vale_uma_vez(self):
        await self.abrir("Oi!")
        for quem in (self.visitante, self.membro(90, "Intruso")):
            interacao = self.clique(quem)
            await self.parcerias.apertou(interacao, "aprovar", 1)
            self.assertIn("botão é da equipe", self.dito(interacao))
            interacao.response.send_modal.assert_not_awaited()
        interacao = self.clique(self.visitante)
        await self.parcerias.decidir(interacao, 1, True, "")
        self.assertEqual((await self.propostas.buscar(1)).etapa, TRIAGEM)
        self.enviadas.clear()
        await self.parcerias.decidir(self.clique(self.equipe), 1, True, "Mandem o texto de divulgação.")
        parceria = await self.propostas.buscar(1)
        self.assertEqual((parceria.etapa, parceria.aberta), (APROVADA, True))
        self.assertIn("Mandem o texto", self.em(TICKET)[0])
        repetida = self.clique(self.dono)
        await self.parcerias.decidir(repetida, 1, False, "não")
        self.assertIn("já foi decidida", self.dito(repetida))

    async def test_recusa_encerra_guarda_a_conversa_e_libera_nova_proposta(self):
        await self.abrir("Oi!")
        self.enviadas.clear()
        await self.parcerias.decidir(self.clique(self.dono), 1, False, "Buscamos outro perfil.")
        parceria = await self.propostas.buscar(1)
        self.assertEqual((parceria.etapa, parceria.aberta), (RECUSADA, False))
        self.assertIn(["parceria-1.txt"], [arquivos for *_, arquivos in self.enviadas])
        self.assertIn("roxy:parceria:apagar:1", self.em(TICKET)[-1])
        self.bot.http.edit_channel_permissions.assert_awaited()
        self.assertFalse(self.parcerias.e_ticket(TICKET))
        await self.abrir("Oi de novo!")
        self.assertIn("Propostas anteriores", self.em(SOLICITACOES)[-1])

    async def test_sem_ia_a_equipe_assume(self):
        await self.abrir(erro(401, "invalid_api_key"))
        self.assertEqual((await self.propostas.buscar(1)).etapa, EQUIPE)
        self.assertIn("já está com a equipe", self.em(TICKET)[-1])
        self.assertIn("estou sem IA", self.em(SOLICITACOES)[-1])

    async def test_sem_acesso_ao_canal_a_gerencia_recebe(self):
        permissoes = discord.TextChannel.permissions_for

        def sem_acesso(canal, quem):
            return discord.Permissions.none() if canal.id == SOLICITACOES else permissoes(canal, quem)

        with patch.object(discord.TextChannel, "permissions_for", sem_acesso):
            await self.abrir("Oi!")
        self.assertEqual(self.em(SOLICITACOES), [])
        self.assertIn("roxy:parceria:aprovar:1", self.em(GERENCIA)[0])

    async def test_falha_ao_abrir_nao_deixa_rastro(self):
        self.bot.http.create_channel = AsyncMock(side_effect=discord.Forbidden(Mock(status=403, reason="x"), "x"))
        self.assertIn("Gerenciar canais", self.dito(await self.abrir()))
        self.assertEqual(await self.propostas.abertas(), [])
        self.bot.http.create_channel = self._criar_canal
        self.bot.http.delete_channel = AsyncMock()
        with patch.object(self.propostas, "abrir", AsyncMock(side_effect=OperationalError("x", {}, Exception()))):
            self.assertIn("Tente de novo", self.dito(await self.abrir()))
        self.bot.http.delete_channel.assert_awaited_once()

    async def test_ninguem_fica_esquecido(self):
        await self.abrir("Oi!")
        hora = parcerias.HORA

        async def passar(horas):
            self.enviadas.clear()
            with patch.object(parcerias.time, "time", return_value=time.time() + horas * hora):
                await self.parcerias._acompanhar(await self.propostas.buscar(1))

        await passar(25)
        self.assertIn("ainda está aberta", self.em(TICKET)[0])
        await passar(26)
        self.assertEqual(self.enviadas, [])
        await passar(73)
        self.assertEqual((await self.propostas.buscar(1)).etapa, ENCERRADA)

    async def test_quem_pediu_uma_pessoa_continua_esperando(self):
        await self.abrir("Oi!")
        for _ in range(2):
            await self.parcerias.apertou(self.clique(self.visitante), "chamar", 1)
        self.assertEqual(sum("Precisam de vocês" in texto for texto in self.em(SOLICITACOES)), 1)
        await self.escrever("alguém aí?", "A equipe já foi avisada!")
        with patch.object(parcerias.time, "time", return_value=time.time() + 73 * parcerias.HORA):
            await self.parcerias._acompanhar(await self.propostas.buscar(1))
            await self.parcerias._acompanhar(await self.propostas.buscar(1))
        self.assertEqual(sum("espera vocês" in texto for texto in self.em(SOLICITACOES)), 1)
        self.assertTrue((await self.propostas.buscar(1)).aberta)

    async def test_responde_o_que_chegou_durante_um_deploy(self):
        await self.abrir("Oi!")
        await self.parcerias._retomar(await self.propostas.buscar(1))
        self.assertEqual(len(self.pedidos), 1)
        self._mensagem(TICKET, "Somos de RPG", self.visitante)
        self.respostas = ["Que legal!"]
        await self.parcerias._retomar(await self.propostas.buscar(1))
        self.assertIn("Que legal!", self.em(TICKET)[-1])

    async def test_gerencia_pergunta_e_ticket_sobrevive_a_um_deploy(self):
        await self.abrir("Oi!")
        for argumentos, trecho in ((None, "Em triagem"), (1, "300 membros"), (9, "Não existe")):
            self.assertIn(trecho, await self.parcerias.texto_situacao(1, argumentos))
        await self.parcerias.cog_unload()
        self.parcerias.tickets = set()
        await asyncio.sleep(0)
        await self.parcerias.cog_load()
        self.assertTrue(self.parcerias.e_ticket(TICKET))

    async def test_cartao_cheio_cabe_no_discord(self):
        longo = {campo: "ç" * 900 for campo in parcerias.CAMPOS}
        parceria = await self.propostas.abrir(1, 5, 6, longo)
        parceria.verificacao, parceria.dossie = "x" * 2000, "y" * 3000
        anteriores = [SimpleNamespace(id=10**6, criado_em=1798783744, etapa=ENCERRADA)] * 5
        view = cartao_equipe(parceria, anteriores)
        self.assertLess(view.content_length(), 4000)

    async def test_convite_em_ticket_nao_e_spam(self):
        await self.abrir("Oi!")
        protecao = self.bot.get_cog("Protecao")
        await self.memoria.ajustar(1, convites="bloquear")
        with patch.object(protecao, "_conter", AsyncMock()) as conter:
            for canal in (TICKET, CHAT):
                mensagem = discord.Message(
                    state=self.bot._connection, channel=self.servidor.get_channel(canal),
                    data=self._mensagem(canal, "https://discord.gg/gamers", self.visitante),
                )
                mensagem.author = self.visitante
                await protecao.on_message(mensagem)
        conter.assert_awaited_once()


class ConvitesTest(TestCase):
    def test_numero(self):
        casos = {"cerca de 500 membros": 500, "1,2 mil": 1200, "1.2k": 1200, "1.200": 1200, "muitos": None}
        self.assertEqual({texto: numero(texto) for texto in casos}, casos)

    def test_alertas(self):
        servidor = SimpleNamespace(id=1)

        def alertas(link, resposta=None):
            cliente = SimpleNamespace(fetch_invite=AsyncMock(return_value=resposta))
            return " ".join(asyncio.run(verificar(cliente, servidor, link, "300")).alertas)

        novo = discord.utils.time_snowflake(discord.utils.utcnow())
        self.assertIn("menos de 30 dias", alertas("https://discord.gg/abc", convite(novo)))
        self.assertIn("próprio Connect Club", alertas("https://discord.gg/abc", convite(1)))
        self.assertIn("expira", alertas("https://discord.gg/abc", convite(expira=discord.utils.utcnow())))
        self.assertIn("perigoso", alertas("https://dlscord.gg/a"))
        self.assertIn("Não é um convite", alertas("https://instagram.com/x"))
        self.assertEqual(alertas("https://discord.gg/abc", convite()), "")
