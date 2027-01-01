"""Canais liberados para os membros: o comando, o que ela conta e o que ela não conta."""

from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

import discord
from base import CHAT, GERENCIA, SOLICITACOES, TEXTOS, chamada
from test_conversa import ConversaTest as Base

from roxybot.cogs.conversa import LIMITE_PESSOA, PARTE_PUBLICA
from roxybot.ia.cerebro import MODELO_ABERTO
from roxybot.ia.ferramentas import FERRAMENTAS, FERRAMENTAS_PUBLICAS, FUSO, PUBLICAS
from roxybot.ia.memoria import Gasto
from roxybot.ia.personalidade import PERSONALIDADE, PERSONALIDADE_PUBLICA

LIBERAR = f"!canais-roxy liberar <#{CHAT}>"


class CanaisTest(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.lia = self.membro(77, "Lia")

    async def publico(self, texto, *respostas, autor=None, mencionar=True):
        extras = {"mentions": [{"id": "99", "username": "Roxy", "discriminator": "0", "avatar": None}]} if mencionar else {}
        return await self.falar(texto, *respostas, autor=autor or self.lia, canal=CHAT, **extras)

    def fixo(self):
        return "\n".join(bloco["content"][0]["text"] for bloco in self.pedidos[0]["input"][:2])

    async def test_comando_libera_e_remove(self):
        self.assertEqual(await self.publico("<@99> tudo bem?"), [])
        recusa = await self.usar(LIBERAR, self.gerente, canal=GERENCIA)
        self.assertNotIn("liberado", str(recusa[-1][2]))
        envios = await self.usar(LIBERAR, canal=GERENCIA)
        self.assertEqual([envio[1] for envio in envios], [CHAT, GERENCIA])
        self.assertIn("Sou uma IA", str(envios[0][2]))
        self.assertEqual(await self.publico("<@99> tudo bem?", "Oi, Lia!"), ["Oi, Lia!"])
        # Continua valendo depois de um deploy.
        self.assertEqual(await self.memoria.canais_publicos(), {1: {CHAT}})
        # De novo não se apresenta outra vez.
        self.assertEqual(len(await self.usar(LIBERAR, canal=GERENCIA)), 1)
        await self.usar(f"!canais-roxy remover <#{CHAT}>", canal=GERENCIA)
        self.assertEqual(await self.publico("<@99> tudo bem?"), [])

    async def test_canais_que_ela_recusa(self):
        for canal in (GERENCIA, SOLICITACOES, TEXTOS):
            envios = await self.usar(f"!canais-roxy liberar <#{canal}>", canal=GERENCIA)
            self.assertIn("⚠️", str(envios[-1][2]))
        with patch.object(discord.TextChannel, "is_nsfw", return_value=True):
            self.assertIn("+18", str((await self.usar(LIBERAR, canal=GERENCIA))[-1][2]))
        with patch.object(discord.TextChannel, "permissions_for", return_value=discord.Permissions.none()):
            canal = self.servidor.get_channel(CHAT)
            self.assertIn("Enviar mensagens", self.cog._por_que_nao(canal))
        self.assertEqual(self.cog.publicos.get(1, set()), set())

    async def test_nao_leva_nada_interno(self):
        await self.usar(LIBERAR, canal=GERENCIA)
        await self.memoria.guardar_fato(1, None, "Vamos trocar o dono do evento.", 5)
        await self.memoria.guardar_fato(1, None, "Evento toda sexta às 20h.", 5, publico=True)
        await self.memoria.guardar_fato(1, 77, "Está planejando a surpresa do Queiroz.", 77)
        await self.memoria.mudar_vinculo(1, 77, carinho=0, rancor=2, motivo="criticou a equipe na gerência")
        await self.publico("<@99> quando é o evento? me calcula com calma, passo a passo", "Sexta!")
        pedido = self.pedidos[0]
        tudo = str(pedido["input"])
        self.assertIn("toda sexta às 20h", self.fixo())
        self.assertIn("# CANAL ABERTO", self.fixo())
        for interno in ("trocar o dono", "surpresa do Queiroz", "criticou a equipe", str(SOLICITACOES), str(TEXTOS), "porra"):
            self.assertNotIn(interno, tudo)
        self.assertEqual(pedido["model"], MODELO_ABERTO)
        nomes = {item.get("name") for item in pedido["tools"] if item["type"] == "function"}
        self.assertEqual(nomes, PUBLICAS)
        self.assertIn("um membro do servidor; não é o Sants", self.nota())
        # A gerência continua completa.
        await self.falar("Roxy, tudo bem?", "Fala.")
        self.assertIn("trocar o dono", self.fixo())
        self.assertIn("# AJUDANDO A GERÊNCIA", self.fixo())

    async def test_ferramenta_interna_e_recusada_mesmo_se_o_modelo_pedir(self):
        await self.usar(LIBERAR, canal=GERENCIA)
        for nome in ("pedir_moderacao", "aprender", "desaprender", "mudar_sotaque"):
            await self.publico("<@99> faz isso", [chamada(nome)], "Não rola.", autor=self.dono)
            self.assertIn("não existe aqui", self.pedidos[1]["input"][-1]["output"])
        casos = (
            *((chamada("consultar", assunto=a, alvo="1"), "só da gerência") for a in ("ficha", "pedidos", "parcerias", "relatorio")),
            (chamada("criar_lembrete", texto="oi", para="Bia", em_minutos=5, quando=None), "para si mesma"),
            (chamada("mencionar", pessoas=["Bia", "Sants", "Lia"], cargos=["Membro"]), "no máximo 2"),
        )
        for pedido, motivo in casos:
            await self.publico("<@99> vai", [pedido], "Não dá.", autor=self.dono)
            self.assertIn(motivo, self.pedidos[1]["input"][-1]["output"])

    async def test_ensinamento_publico_so_quando_pedem(self):
        def ensinar(texto, publico):
            return [chamada("aprender", informacao=texto, substitui=None, publico=publico)]

        await self.falar("Roxy, aprende isso", ensinar("Segredo.", False), "Ok.")
        self.assertIn("Fica só na gerência", self.pedidos[1]["input"][-1]["output"])
        await self.falar("Roxy, aprende e pode contar pra todos", ensinar("Regra 1.", True), "Ok.")
        self.assertEqual(await self.memoria.fatos(1, None, publico=True), [(2, "Regra 1.")])
        lista = str((await self.usar("!ensinamentos publicar 1", canal=GERENCIA))[-1][2])
        self.assertIn("também nos canais abertos", lista)
        await self.usar("!ensinamentos ocultar 2", canal=GERENCIA)
        self.assertEqual(await self.memoria.fatos(1, None, publico=True), [(1, "Segredo.")])
        lista = str((await self.usar("!ensinamentos", canal=GERENCIA))[-1][2])
        self.assertIn("🌐 `#1`", lista)
        self.assertIn("🔒 `#2`", lista)
        await self.memoria.apagar_fato(1, None, 1)
        self.assertEqual(await self.memoria.fatos(1, None, publico=True), [])

    async def test_membro_controla_a_propria_memoria(self):
        await self.usar(LIBERAR, canal=GERENCIA)
        await self.publico("<@99> gosto de RPG", [chamada("lembrar", fato="Gosta de RPG.", substitui=None)], "Anotado!")
        await self.memoria.guardar_fato(1, 77, "Dito na gerência.", 77)
        visto = str((await self.usar("!memorias", self.lia, canal=CHAT))[-1][2])
        self.assertIn("Gosta de RPG", visto)
        self.assertNotIn("Dito na gerência", visto)
        await self.usar("!memorias apagar", self.lia, canal=CHAT)
        self.assertEqual(await self.memoria.fatos(1, 77), [])
        self.assertIn("só funciona em", str((await self.usar("!ensinamentos", canal=CHAT))[-1][2]))

    async def test_resumo_de_canal_aberto_gera_lembranca_publica(self):
        await self.usar(LIBERAR, canal=GERENCIA)
        resumo = '{"resumo": "Falaram de jogos.", "fatos": [{"pessoa": 1, "fato": "Joga Minecraft."}]}'
        await self.publico("<@99> jogo mine", "Boa!")
        await self.publico("<@99> todo dia", "Viciada!")
        self.respostas = [resumo]
        with patch("roxybot.ia.memoria.RESUMO_PARADA", -5):
            await self.cog._resumir_conversas()
        self.assertEqual([texto for _, texto in await self.memoria.fatos(1, 77, publico=True)], ["Joga Minecraft."])

    async def test_falar_sobre_ela_pode_ficar_sem_resposta(self):
        await self.usar(LIBERAR, canal=GERENCIA)
        self.assertEqual(await self.publico("a roxy é muito boa né", "[silencio]", mencionar=False), [])
        self.assertIn("sobre você ou com outra pessoa", self.nota())
        self.assertEqual(await self.publico("roxy, tá aí?", "Tô!", mencionar=False), ["Tô!"])

    async def test_limites(self):
        await self.usar(LIBERAR, canal=GERENCIA)
        for _ in range(LIMITE_PESSOA):
            await self.publico("<@99> tudo bem?", "Oi.")
        self.assertEqual(await self.publico("<@99> tudo bem?"), [])
        self.bot.http.add_reaction.assert_awaited_once()
        outra = self.membro(78, "Ney")
        self.assertEqual(await self.publico("<@99> tudo bem?", "Oi.", autor=outra), ["Oi."])
        # Acabou a parte dos canais abertos; a da gerência continua.
        dia = f"{datetime.now(FUSO):%Y-%m-%d}"
        await self.memoria.somar_gasto(dia, Gasto(custo=self.cog.orcamento * PARTE_PUBLICA))
        self.assertIn("mesada", (await self.publico("<@99> tudo bem?", autor=outra))[0])
        self.assertEqual(await self.publico("<@99> tudo bem?", autor=outra), [])
        self.assertEqual(await self.falar("Roxy, tudo bem?", "Tô aqui."), ["Tô aqui."])

    async def test_canal_apagado_sai_da_lista(self):
        await self.usar(LIBERAR, canal=GERENCIA)
        await self.cog.on_guild_channel_delete(self.servidor.get_channel(CHAT))
        self.assertEqual(await self.memoria.canais_publicos(), {1: set()})


# Os testes herdados já rodam em test_conversa.py.
for nome in [nome for nome in dir(Base) if nome.startswith("test_")]:
    setattr(CanaisTest, nome, None)
del Base


class PersonalidadeTest(TestCase):
    def test_cada_canal_tem_a_sua(self):
        for texto in (PERSONALIDADE, PERSONALIDADE_PUBLICA):
            self.assertNotIn("<<", texto)
            self.assertIn("# LIMITES", texto)
        for palavra in ("porra", "merda", "caralho", "pedir_moderacao", "!protecao"):
            self.assertIn(palavra, PERSONALIDADE)
            self.assertNotIn(palavra, PERSONALIDADE_PUBLICA)

    def test_ferramentas_publicas(self):
        self.assertEqual({item["name"] for item in FERRAMENTAS_PUBLICAS}, PUBLICAS)
        self.assertLess(len(FERRAMENTAS_PUBLICAS), len(FERRAMENTAS))
