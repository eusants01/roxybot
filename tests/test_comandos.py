"""Executa os comandos do começo ao fim."""

from base import CHAT, GERENCIA, IMPULSOS, VANTAGENS, ServidorTest

from roxybot.cogs import boasvindas, saida, storeclub
from roxybot.equipe import CRIADOR_ID
from roxybot.utils.paineis_booster import BANNER_BOOSTERS


class ComandosTest(ServidorTest):
    async def test_todo_comando_responde(self):
        exemplos = {
            "configurar-boasvindas": f"<#{boasvindas.CANAL_ID}>",
            "configurar-saida": f"<#{saida.CANAL_ID}>",
            "texto-boasvindas": "Oi, {user}",
            "texto-saida": "padrão",
            "ficha": f"<@{CRIADOR_ID}>",
            "configurar-registro": f"<#{CHAT}>",
            "teste-cupom": "STORECLUB5",
            "pedido": "1",
            "comprovante": "1",
        }
        for comando in self.bot.commands:
            with self.subTest(comando.name):
                interno = comando.cog_name in ("Conversa", "Moderacao", "Protecao", "Relatorio")
                canal = GERENCIA if interno else CHAT
                envios = await self.usar(f"!{comando.name} {exemplos.get(comando.name, '')}", canal=canal)
                self.assertEqual(envios[-1][1], canal)
                self.assertNotIn("deu errado", str(envios[-1][2]))
                self.assertNotIn("Não consegui", str(envios[-1][2]))

    async def test_painel_tem_um_comando_e_nao_duplica(self):
        paineis = [c.name for c in self.bot.commands if "painel" in c.name]
        self.assertCountEqual(paineis, ["painel-vantagens", "painel-parcerias", "painel-storeclub", "painel-cupons", "painel-suporte"])
        for esperado in ("envia", "edita"):
            acao, canal, _, anexos = (await self.usar("!painel-vantagens"))[0]
            self.assertEqual((acao, canal, anexos), (esperado, VANTAGENS, ["boosters.jpg"]))
        self.salvas.clear()
        self.assertEqual((await self.usar("!painel-vantagens"))[0][0], "envia")

    async def test_mural_apagado_nao_volta_sozinho(self):
        cog = self.bot.get_cog("NotificarBooster")
        await cog.on_ready()
        self.assertEqual([canal for _, canal, _, _ in self.enviadas], [IMPULSOS])
        self.salvas.clear()
        await cog.on_ready()
        self.assertEqual(len(self.enviadas), 1)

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
            ("!memorias", None, "só funciona em"),
            ("!ficha 5", None, "só funciona em"),
            ("!relatorio", None, "só funciona em"),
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
        for banner in (boasvindas.BANNER, saida.BANNER, BANNER_BOOSTERS, storeclub.BANNER_STORECLUB):
            self.assertTrue(banner.is_file(), banner)
