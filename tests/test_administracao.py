"""Proteção, pedidos de moderação, registro e relatório."""

import asyncio
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
from base import CARGO_MOD, CHAT, GERENCIA, IMPULSOS, ServidorTest, usuario

from roxybot.equipe import CHEFES, DONO_ID
from roxybot.moderacao.casos import DIA, duracao
from roxybot.moderacao.deteccao import VigiaEntradas, VigiaMensagens, link_de_golpe

GOLPE = "nitro grátis galera https://dlscord.com/nitro"


class AdministracaoTest(ServidorTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.moderacao = self.bot.get_cog("Moderacao")
        self.protecao = self.bot.get_cog("Protecao")
        self.queiroz = self.membro(DONO_ID, "Queiroz")
        self.mod = self.membro(50, "Moderadora", cargos=(CARGO_MOD,))
        self.discord = {}
        for classe, nome in (
            (discord.Member, "timeout"), (discord.Member, "kick"), (discord.Member, "send"), (discord.Guild, "ban"),
            (discord.Guild, "unban"), (discord.Guild, "edit"), (discord.TextChannel, "delete_messages"),
        ):
            troca = patch.object(classe, nome, AsyncMock())
            self.discord[nome] = troca.start()
            self.addCleanup(troca.stop)

    def textos(self):
        return [str(corpo["components"]) for _, _, corpo, _ in self.enviadas]

    async def pedir(self, medida="banir", quem=None, alvo=None, motivo="golpe", minutos=0):
        self.enviadas.clear()
        return await self.moderacao.pedir(
            self.servidor, quem or self.mod, alvo or self.visitante, medida, motivo, minutos
        )

    async def apertar(self, quem, acao, alvo):
        """Aperta um botão da última mensagem enviada. Devolve (aviso só para quem clicou, cartão editado)."""
        dados = self.salvas[self.ultimo_id]
        mensagem = discord.Message(state=self.bot._connection, channel=self.servidor.get_channel(GERENCIA), data=dados)
        interacao = Mock(user=quem, guild=self.servidor, message=mensagem, edit_original_response=AsyncMock())
        interacao.response = Mock(defer=AsyncMock(), send_message=AsyncMock(), is_done=Mock(return_value=False))
        interacao.response.defer.side_effect = lambda: interacao.response.is_done.configure_mock(return_value=True)
        interacao.followup.send = AsyncMock()
        await self.moderacao.apertou(interacao, acao, alvo)
        avisos = [*interacao.response.send_message.await_args_list, *interacao.followup.send.await_args_list]
        editado = interacao.edit_original_response.await_args
        return (
            str(avisos[0].kwargs["view"].to_components()) if avisos else "",
            str(editado.kwargs["view"].to_components()) if editado else "",
        )

    async def test_so_os_chefes_confirmam_e_so_uma_vez(self):
        self.assertIn("Nada foi aplicado ainda", await self.pedir())
        self.assertIn("roxy:mod:confirmar:1", self.textos()[0])
        self.assertCountEqual(self.enviadas[0][2]["allowed_mentions"]["users"], list(CHEFES))
        aviso, _ = await self.apertar(self.mod, "confirmar", 1)
        self.assertIn("decidem pedidos", aviso)
        self.discord["ban"].assert_not_awaited()
        _, cartao = await self.apertar(self.queiroz, "confirmar", 1)
        self.discord["ban"].assert_awaited_once()
        self.assertIn("Aplicado", cartao)
        self.assertNotIn("custom_id", cartao)
        aviso, _ = await self.apertar(self.dono, "confirmar", 1)
        self.assertIn("já foi decidido", aviso)
        self.discord["ban"].assert_awaited_once()
        self.assertIn("Banimento", await self.moderacao.texto_ficha(self.servidor, self.visitante))

    async def test_botao_antigo_funciona_depois_de_um_deploy(self):
        """Passa pelo caminho real do discord.py, sem nenhuma view guardada em memória."""
        await self.pedir()
        estado = self.bot._connection
        estado._view_store._views.clear()
        dados = {"id": "1", "application_id": "99", "type": 3, "token": "x", "version": 1, "guild_id": "1"}
        dados |= {"channel_id": str(GERENCIA), "channel": {"id": str(GERENCIA), "type": 0}, "message": self.salvas[self.ultimo_id]}
        dados |= {"data": {"custom_id": "roxy:mod:confirmar:1", "component_type": 2}, "locale": "pt-BR"}
        pessoa = {"user": usuario(DONO_ID, "Queiroz"), "roles": [], "joined_at": None, "flags": 0, "permissions": "0"}
        dados |= {"member": pessoa, "entitlements": [], "authorizing_integration_owners": {}, "attachment_size_limit": 1}
        with patch.object(self.moderacao, "apertou", AsyncMock()) as apertou:
            estado.parse_interaction_create(dados)
            await asyncio.sleep(0.05)
        self.assertEqual(apertou.await_args.args[1:], ("confirmar", 1))

    async def test_recusar_e_pedido_vencido_nao_aplicam(self):
        await self.pedir()
        _, cartao = await self.apertar(self.dono, "recusar", 1)
        self.assertIn("Recusado", cartao)
        await self.pedir()
        with patch("roxybot.cogs.moderacao.time.time", return_value=time.time() + 8 * DIA):
            _, cartao = await self.apertar(self.dono, "confirmar", 2)
        self.assertIn("venceu", cartao)
        self.discord["ban"].assert_not_awaited()

    async def test_ninguem_pune_chefe_nem_quem_esta_acima(self):
        self.assertIn("chefe do servidor", await self.pedir(alvo=self.dono))
        self.assertIn("chefe do servidor", await self.pedir(alvo=self.queiroz, quem=self.dono))
        self.assertIn("não vou me punir", await self.pedir(alvo=self.servidor.me, quem=self.dono))
        self.assertIn("cargo acima", await self.pedir(alvo=self.membro(51, "Mod2", cargos=(CARGO_MOD,))))
        self.assertIn("1 minuto a 28 dias", await self.pedir("castigar", minutos=0))
        self.assertIn("Faltou o motivo", await self.pedir(motivo=" "))
        self.assertEqual(self.enviadas, [])

    async def test_castigo_avisa_por_dm(self):
        await self.pedir("castigar", minutos=90, motivo="flood no chat")
        _, cartao = await self.apertar(self.dono, "confirmar", 1)
        self.assertEqual(self.discord["timeout"].await_args.args[0].total_seconds(), 5400)
        self.assertIn("flood no chat", str(self.discord["send"].await_args.kwargs["view"].to_components()))
        self.assertIn("avisada por DM", cartao)

    async def test_golpe_e_apagado_e_a_gerencia_decide(self):
        await self.mandar(GOLPE)
        self.discord["delete_messages"].assert_awaited_once()
        self.discord["timeout"].assert_not_awaited()
        self.assertEqual([canal for _, canal, _, _ in self.enviadas], [GERENCIA])
        self.assertNotIn("https://dlscord.com", self.textos()[0])
        aviso, _ = await self.apertar(self.mod, "banir", self.visitante.id)
        self.assertIn("Banir membros", aviso)
        _, cartao = await self.apertar(self.mod, "castigar", self.visitante.id)
        self.discord["timeout"].assert_awaited_once()
        self.assertIn("dlscord", cartao)
        self.assertIn("caso #1", cartao)
        self.assertNotIn("custom_id", cartao)
        # Repetiu logo depois: apaga de novo, sem encher a gerência.
        await self.mandar(GOLPE)
        self.assertEqual(self.discord["delete_messages"].await_count, 2)
        self.assertEqual(self.enviadas, [])

    async def test_automatico_castiga_e_equipe_fica_de_fora(self):
        await self.usar("!protecao automatico", canal=GERENCIA)
        await self.mandar(GOLPE)
        self.discord["timeout"].assert_awaited_once()
        self.assertIn("caso #1", self.textos()[0])
        for autor, canal in ((self.dono, CHAT), (self.visitante, GERENCIA)):
            await self.mandar(GOLPE, autor, canal)
            self.assertEqual(self.enviadas, [])
        await self.usar("!protecao desligada", canal=GERENCIA)
        await self.mandar(GOLPE, self.membro(60, "Outro"))
        self.discord["delete_messages"].assert_awaited_once()

    async def test_raid_chama_os_chefes_e_segura_as_boas_vindas(self):
        entrada = self.bot.get_cog("BoasVindas")
        entrada.enviar = AsyncMock()
        agora = discord.utils.time_snowflake(discord.utils.utcnow())
        for i in range(6):
            novo = self.membro(agora + i, f"conta{i}")
            await self.protecao.on_member_join(novo)
            await entrada.on_member_join(novo)
        self.assertEqual(len(self.enviadas), 1)
        self.assertCountEqual(self.enviadas[0][2]["allowed_mentions"]["users"], list(CHEFES))
        self.assertEqual(entrada.enviar.await_count, 4)
        self.assertEqual((await self.db.event_counts(1))[0], 6)
        _, cartao = await self.apertar(self.queiroz, "pausar", 0)
        self.assertIn("invites_disabled_until", self.discord["edit"].await_args.kwargs)
        self.assertIn("roxy:mod:retomar", cartao)

    async def test_convite_so_e_barrado_quando_pedirem(self):
        convite = SimpleNamespace(guild=SimpleNamespace(id=777))
        with patch.object(self.bot, "fetch_invite", AsyncMock(return_value=convite)):
            await self.mandar("entra aí https://discord.gg/outro")
            self.assertEqual(self.enviadas, [])
            await self.usar("!protecao convites bloquear", canal=GERENCIA)
            await self.mandar("entra aí https://discord.gg/outro")
        self.assertIn("convite de outro servidor", self.textos()[0])

    async def test_registro_fica_calado_ate_escolherem_o_canal(self):
        registro = self.bot.get_cog("Registro")
        apagada = self.criar("mensagem secreta", self.visitante, CHAT)
        interna = self.criar("assunto da gerência", self.visitante, GERENCIA)
        self.enviadas.clear()
        await registro.on_message_delete(apagada)
        self.assertEqual(self.enviadas, [])
        await self.usar(f"!configurar-registro <#{IMPULSOS}>")
        self.enviadas.clear()
        await registro.on_message_delete(apagada)
        await registro.on_message_delete(interna)
        self.assertEqual([canal for _, canal, _, _ in self.enviadas], [IMPULSOS])
        self.assertIn("mensagem secreta", self.textos()[0])
        castigo = SimpleNamespace(
            action=discord.AuditLogAction.member_update, user_id=5, guild=self.servidor, target=self.visitante,
            before=SimpleNamespace(), after=SimpleNamespace(timed_out_until=discord.utils.utcnow()), reason="flood",
        )
        await registro.on_audit_log_entry_create(castigo)
        self.assertIn("flood", self.textos()[1])

    async def test_relatorio_e_fim_de_impulso(self):
        await self.db.record_event(guild_id=1, member_id=2, event_type="join", display_name="x")
        await self.pedir("advertir")
        texto = await self.bot.get_cog("Relatorio").texto(self.servidor, 7)
        self.assertIn("**Entraram:** 1", texto)
        self.assertIn("**Pedidos esperando decisão:** 1", texto)
        self.enviadas.clear()
        booster = self.membro(70, "Leo", "2026-12-01T00:00:00+00:00")
        await self.bot.get_cog("NotificarBooster").on_member_update(booster, self.membro(70, "Leo"))
        self.assertEqual([canal for _, canal, _, _ in self.enviadas], [GERENCIA])

    def criar(self, texto, autor, canal):
        dados = self._mensagem(canal, texto, autor)
        mensagem = discord.Message(state=self.bot._connection, channel=self.servidor.get_channel(canal), data=dados)
        mensagem.author = autor
        return mensagem

    async def mandar(self, texto, autor=None, canal=CHAT):
        self.enviadas.clear()
        await self.protecao.on_message(self.criar(texto, autor or self.visitante, canal))


class DeteccaoTest(TestCase):
    def test_links(self):
        for texto in (
            "https://dlscord.com/nitro", "https://disc0rd.gift/x", "https://discrod.com", "https://steamcommunlty.com/t",
            "free nitro https://abc.xyz", "robux grátis https://bit.ly/3", "[https://discord.com/gift](https://mau.site/x)",
        ):
            self.assertIsNotNone(link_de_golpe(texto), texto)
        for texto in (
            "https://discord.com/channels/1/2", "https://discords.com/bots", "https://discord.me/x", "https://discord.js.org",
            "jogo grátis na steam https://youtu.be/x", "robux grátis é golpe https://www.youtube.com/watch?v=1",
            "[meu site](https://google.com)", "[youtube.com](https://www.youtube.com/a)", "ganhei nitro de presente",
            "https://store.steampowered.com/app/1", "https://record.com", "https://robloxstudio.dev",
        ):
            self.assertIsNone(link_de_golpe(texto), texto)

    def test_conversa_animada_nao_e_spam(self):
        vigia = VigiaMensagens()
        falas = ["kkkkk", "mano", "kkkkk", "não acredito", "kkkkk", "KKKK", "gente", "socorro", "kkkkk", "morri"]
        for i, fala in enumerate(falas):
            self.assertIsNone(vigia.conferir(i * 1.2, 1, 1, i, fala))

    def test_repeticao_espalhada_e_enxurrada(self):
        texto = "entrem no meu servidor pessoal"
        vigia = VigiaMensagens()
        achados = [vigia.conferir(i, 1, canal, i, texto) for i, canal in enumerate((1, 2, 3))]
        self.assertEqual(([a and a.tipo for a in achados], len(achados[2].mensagens)), ([None, None, "espalhada"], 3))
        vigia = VigiaMensagens()
        achados = [vigia.conferir(i, 1, 1, i, f"fala número {i}") for i in range(12)]
        self.assertIn("flood", [a.tipo for a in achados if a])
        self.assertEqual(vigia.conferir(50, 1, 1, 1, "oi", mencoes=9).tipo, "mencoes")

    def test_divulgacao_nao_e_raid(self):
        vigia = VigiaEntradas()
        self.assertFalse(any(vigia.registrar(i * 4, i, 400) for i in range(60)))
        self.assertTrue(any(vigia.registrar(1000 + i, 100 + i, 1) for i in range(5)))

    def test_duracao(self):
        self.assertEqual([duracao(m) for m in (5, 60, 90, 1440, 2885)], ["5 min", "1 h", "1 h 30 min", "1 dia", "2 dias 5 min"])
