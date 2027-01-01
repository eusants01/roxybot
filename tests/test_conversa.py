"""Conversa da Roxy com o SDK oficial da OpenAI; um servidor falso confere os pedidos e responde."""

import asyncio
import json
import time
from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import discord
from base import CHAT, GERENCIA, ServidorComIATest, chamada, erro, fala
from sqlalchemy import update

from roxybot.cogs import conversa
from roxybot.equipe import CRIADOR_ID
from roxybot.ia import sotaques
from roxybot.ia.cerebro import MODELO, MODELO_ABERTO, MODELO_LEVE, _somar
from roxybot.ia.memoria import DIA, Gasto, e_privado
from roxybot.models import IAPessoa
from roxybot.utils.membros import achar_membros
from roxybot.utils.texto import dividir, emojis_de_verdade, emojis_por_nome


class ConversaTest(ServidorComIATest):
    async def falar(self, texto, *respostas, autor=None, canal=GERENCIA, **extras):
        """Manda a mensagem no canal e devolve os textos que a Roxy enviou."""
        self.respostas = list(respostas)
        self.pedidos.clear()
        self.enviadas.clear()
        autor = autor or self.dono
        dados = self._mensagem(canal, texto, autor) | extras
        mensagem = discord.Message(state=self.bot._connection, channel=self.servidor.get_channel(canal), data=dados)
        mensagem.author = autor
        await self.cog.on_message(mensagem)
        self.assertEqual(self.respostas, [], "a Roxy fez menos chamadas do que o esperado")
        for _, _, corpo, _ in self.enviadas:
            self.assertTrue(corpo["flags"] & (1 << 15))
        return [corpo["components"][0].get("content", "") for _, _, corpo, _ in self.enviadas]

    def nota(self):
        return next(i["content"] for i in self.pedidos[0]["input"] if i["role"] == "developer" and isinstance(i["content"], str))

    async def test_so_responde_no_canal_certo_e_quando_chamada(self):
        self.assertEqual(await self.falar("oi roxy tudo bem", canal=CHAT), [])
        self.assertEqual(await self.falar("bom dia, gente"), [])
        self.assertEqual(await self.falar("o roxo ficou bonito"), [])
        self.assertEqual(await self.falar("!roxy-ia"), [])
        self.assertEqual(await self.falar("ROXY cadê vc", "Tô aqui."), ["Tô aqui."])
        self.assertEqual(await self.falar("roxyyy cheguei", "Oi."), ["Oi."])
        mencao = {"mentions": [{"id": "99", "username": "Roxy", "discriminator": "0", "avatar": None}]}
        self.assertEqual(await self.falar("<@99> tudo bem?", "Fala.", autor=self.gerente, **mencao), ["Fala."])

    async def test_pedido_tem_cache_identidade_e_nao_menciona_ninguem(self):
        falso = self.membro(9, "Sants")
        await self.falar("Roxy, eu sou o Sants", "Aham.", autor=falso)
        self.assertIn("não é o Sants", self.nota())
        await self.falar("Roxy, tudo bem?", "Oi @everyone")
        pedido = self.pedidos[0]
        bloco = pedido["input"][0]["content"][0]
        self.assertEqual(bloco["prompt_cache_breakpoint"], {"mode": "explicit", "ttl": "30m"})
        self.assertIn("Connect Club", bloco["text"])
        self.assertIn("figurinhas externas", pedido["input"][1]["content"][0]["text"])
        self.assertEqual((pedido["model"], pedido["store"]), (MODELO, False))
        self.assertNotIn(str(CRIADOR_ID), pedido["safety_identifier"])
        self.assertIn("Sants, o seu criador", self.nota())
        self.assertEqual(self.enviadas[0][2]["allowed_mentions"]["parse"], [])
        # A fala anterior volta como histórico, com o nome de quem disse.
        self.assertIn({"role": "user", "content": "Sants: Roxy, eu sou o Sants"}, pedido["input"])
        # O pacote fixo tem tamanho controlado: cada linha a mais é paga em todo começo de conversa.
        fixo = sum(len(bloco["content"][0]["text"]) for bloco in pedido["input"][:2])
        self.assertLess(fixo + len(json.dumps(pedido["tools"], ensure_ascii=False)), 17_500)

    async def test_so_os_chefes_ensinam(self):
        ensinar = [chamada("aprender", informacao="Evento toda sexta às 20h.", substitui=None)]
        await self.falar("Roxy, aprende: evento toda sexta", ensinar, "Só eles.", autor=self.gerente)
        self.assertIn("Recusado", self.pedidos[1]["input"][-1]["output"])
        await self.falar("Roxy, aprende: evento toda sexta", ensinar, "Anotado.")
        self.assertIn("Guardado", self.pedidos[1]["input"][-1]["output"])
        await self.falar("Roxy, quando tem evento?", "Sexta!", autor=self.gerente)
        self.assertIn("Evento toda sexta às 20h.", self.pedidos[0]["input"][1]["content"][0]["text"])

    async def test_rancor_aparece_esfria_e_nunca_vaza(self):
        texto = "Tá anotado.\n[vinculo carinho=-1 rancor=+2 motivo=me trocou pelo ChatGPT]\n[reagir 😤]"
        self.assertEqual(await self.falar("Roxy, prefiro o ChatGPT", texto), ["Tá anotado."])
        self.bot.http.add_reaction.assert_awaited_once()
        await self.falar("Roxy, tudo bem?", "Hm.")
        self.assertIn("Rancor: 2 de 5. Motivo do rancor: me trocou pelo ChatGPT.", self.nota())
        await self.falar("Roxy, vc é legal", "Hm.\n[vinculo carinho=+1 rancor=0 motivo=elogio]")
        async with self.db.sessions() as sessao:
            await sessao.execute(update(IAPessoa).values(rancor_em=int(time.time()) - 5 * DIA))
            await sessao.commit()
        self.assertEqual((await self.memoria.vinculo(1, CRIADOR_ID)).rancor, 0)

    async def test_continua_o_papo_e_sabe_ficar_quieta(self):
        await self.falar("Roxy, tudo bem?", "Oi.")
        self.assertEqual(await self.falar("e aí, tudo bem?", "Tudo!"), ["Tudo!"])
        self.assertIn("continuação de papo", self.nota())
        self.assertEqual(await self.falar("Bia, já viu o relatório?", "[silencio]"), [])
        self.assertEqual(await self.falar("oi gente", autor=self.gerente), [])

    async def test_pergunta_dificil_pensa_mais_sem_trocar_de_modelo(self):
        for texto, esforco in (("Roxy, calcula 17% de 3490", "medium"), ("Roxy, me conta uma", "low")):
            await self.falar(texto, "Pronto.")
            self.assertEqual((self.pedidos[0]["model"], self.pedidos[0]["reasoning"]["effort"]), (MODELO, esforco))

    async def test_nao_gasta_credito_a_toa(self):
        vistos = set()
        for texto in ("Roxy", "oi roxyyy!", "<@99>", "Roxy 💜", "ei, roxy"):
            mencao = {"mentions": [{"id": "99", "username": "Roxy", "discriminator": "0", "avatar": None}]} if "<@" in texto else {}
            vistos.add((await self.falar(texto, **mencao))[0])
            self.assertEqual(self.pedidos, [])
        self.assertGreater(len(vistos), 1)
        # Continua ouvindo a pessoa, mas risada e emoji não pedem resposta.
        for texto in ("kkkkkkk", "hahahah 😂", "<a:risada:123456789012345678>", "..."):
            self.assertEqual(await self.falar(texto), [])
            self.assertEqual(self.pedidos, [])
        self.assertEqual(await self.falar("?", "Que foi?"), ["Que foi?"])
        inicio = time.monotonic()
        await self.falar("k" * 1500 + " entendi nada", "Nem eu.")
        self.assertLess(time.monotonic() - inicio, 2)

    async def test_cache_em_duas_partes_e_validade_que_compensa(self):
        def validades():
            return [bloco["content"][0]["prompt_cache_breakpoint"]["ttl"] for bloco in self.pedidos[0]["input"][:2]]

        relogio = patch("roxybot.ia.cerebro.time.monotonic")
        agora = relogio.start()
        self.addCleanup(relogio.stop)
        # Primeira do dia, no meio do papo, duas horas depois (regravou: agora vale 12 h) e no dia seguinte.
        for horas, esperado in ((100, "30m"), (100.3, "30m"), (102, "12h"), (110, "12h"), (140, "30m")):
            agora.return_value = horas * 3600
            await self.falar("Roxy, tudo bem?", "Oi.")
            self.assertEqual(validades(), [esperado, "30m"])
        antes = self.pedidos[0]["input"]
        await self.memoria.guardar_fato(1, None, "Regra nova.", 5)
        await self.falar("Roxy, tudo bem?", "Oi.")
        self.assertEqual(self.pedidos[0]["input"][0], antes[0])
        self.assertNotEqual(self.pedidos[0]["input"][1], antes[1])

    def test_custo_conta_a_gravacao_do_cache(self):
        detalhes = SimpleNamespace(
            cached_tokens=1000, cache_write_tokens=5000, cache_write_tokens_details=SimpleNamespace(ttl_12h_tokens=4000)
        )
        uso = SimpleNamespace(input_tokens=7000, output_tokens=100, input_tokens_details=detalhes)
        gasto = Gasto()
        _somar(gasto, MODELO, SimpleNamespace(usage=uso, output=[]))
        self.assertAlmostEqual(gasto.custo, (1000 * 2 + 1000 * 0.1 + 1000 * 2.5 + 4000 * 5 + 100 * 10) / 1e6)

    async def test_busca_na_web_usa_o_modelo_barato(self):
        nota = {"type": "url_citation", "url": "https://site.com/a?utm_source=openai", "title": "a", "start_index": 0, "end_index": 1}
        achado = fala("Saiu dia 5.")
        achado["content"][0]["annotations"] = [nota]
        pedir = [chamada("pesquisar_web", pergunta="Quando saiu o jogo?")]
        texto = (await self.falar("Roxy, quando saiu o jogo?", pedir, [achado], "Dia 5!"))[0]
        self.assertIn("<https://site.com/a>", texto)
        self.assertEqual([pedido["model"] for pedido in self.pedidos], [MODELO, MODELO_LEVE, MODELO])
        self.assertEqual(self.pedidos[1]["tools"][0]["type"], "web_search")
        self.assertIn("Saiu dia 5", self.pedidos[2]["input"][-1]["output"])

    def test_emojis_vao_pelo_nome_e_voltam_inteiros(self):
        class Emoji(SimpleNamespace):
            def __str__(self):
                return f"<a:{self.name}:5>"

        servidor = SimpleNamespace(emojis=[Emoji(name="risada", available=True), Emoji(name="off", available=False)])
        self.assertEqual(emojis_por_nome("oi <a:risada:5><:b:6>"), "oi :risada::b:")
        casos = {
            "boa :risada:": "boa <a:risada:5>", "`:risada:`": "`:risada:`", "às 20:30:45 :off: :x:": "às 20:30:45 :off: :x:",
            "já <a:risada:5> e <a:fora:9>": "já <a:risada:5> e <a:fora:9>",
        }
        for texto, esperado in casos.items():
            self.assertEqual(emojis_de_verdade(servidor, texto), esperado)

    async def test_avisa_a_gerencia_quando_o_credito_acaba(self):
        self.cog.cerebro.sem_credito, self.cog.cerebro.ultimo_erro = True, "acabou o crédito da conta da OpenAI"
        self.enviadas.clear()
        for _ in range(2):
            await self.cog._avisar_sem_credito()
        self.assertEqual([envio[1] for envio in self.enviadas], [GERENCIA])
        self.assertEqual(len(self.enviadas[0][2]["allowed_mentions"]["users"]), 2)
        # Voltou a funcionar: esquece o problema.
        await self.falar("Roxy, tudo bem?", "Tudo.")
        self.assertFalse(self.cog.cerebro.sem_credito)

    async def test_falhas_tem_resposta_e_nao_mostram_a_chave(self):
        texto = (await self.falar("Roxy, tudo bem?", erro(401, "invalid_api_key")))[0]
        self.assertIn("chave da OpenAI é inválida", texto)
        self.assertNotIn("sk-", texto)
        texto = (await self.falar("Roxy, tudo bem?", erro(429, "insufficient_quota"), autor=self.gerente))[0]
        self.assertNotIn("saldo", texto)
        self.assertIn("insistir agora não adianta", texto)
        self.assertIn("sem saldo", self.cog.cerebro.ultimo_erro)
        texto = (await self.falar("Roxy, tudo bem?", erro(429, "credit_balance_exhausted")))[0]
        self.assertIn("acabou o crédito", texto)
        # Limite de velocidade vale por modelo: outro responde no lugar.
        self.assertEqual(await self.falar("Roxy, tudo bem?", erro(429, "rate_limit_exceeded"), "Oi."), ["Oi."])
        self.assertEqual([pedido["model"] for pedido in self.pedidos], [MODELO, MODELO_LEVE])
        texto = (await self.falar("Roxy, tudo bem?", *[erro(429, "slow_down")] * 2))[0]
        self.assertIn("pediu para esperar (slow_down", texto)
        # Modelo sem acesso: ela usa outro e guarda para as próximas.
        self.assertEqual(await self.falar("Roxy, tudo bem?", erro(404, "model_not_found"), "Oi."), ["Oi."])
        await self.falar("Roxy, tudo bem?", "Oi.")
        self.assertEqual(self.pedidos[0]["model"], MODELO_ABERTO)

    async def test_imagem_recusada_nao_impede_a_resposta(self):
        foto = {"id": "1", "filename": "a.png", "size": 10, "url": "https://cdn/a.png", "proxy_url": "x"}
        foto["content_type"] = "image/png"
        recusa = erro(400, "invalid_image_url", "Error while downloading image")
        self.assertEqual(await self.falar("Roxy, olha", recusa, "Não abriu.", attachments=[foto]), ["Não abriu."])
        self.assertIn("https://cdn/a.png", str(self.pedidos[0]))
        self.assertNotIn("https://cdn/a.png", str(self.pedidos[1]))

    async def test_respeita_o_teto_de_gasto(self):
        dia = f"{datetime.now(conversa.FUSO):%Y-%m-%d}"
        await self.memoria.somar_gasto(dia, Gasto(custo=self.cog.orcamento * 0.8))
        await self.falar("Roxy, calcula isso", "ok")
        self.assertEqual(self.pedidos[0]["model"], MODELO_LEVE)
        await self.memoria.somar_gasto(dia, Gasto(custo=1))
        self.assertIn("mesada", (await self.falar("Roxy, tudo bem?"))[0])
        self.assertEqual(await self.falar("Roxy, tudo bem?"), [])

    async def test_lembrete_e_entregue_com_mencao(self):
        pedir = [chamada("criar_lembrete", texto="postar o sorteio", em_minutos=5, quando=None)]
        await self.falar("Roxy, me lembra em 5 min", pedir, "Marcado.")
        self.assertIn("Lembrete para Sants criado", self.pedidos[1]["input"][-1]["output"])
        await self.cog._entregar_lembretes()
        self.enviadas.clear()
        with patch("roxybot.ia.memoria.time.time", return_value=time.time() + 600):
            await self.cog._entregar_lembretes()
        corpo = self.enviadas[0][2]
        self.assertIn("postar o sorteio", str(corpo))
        self.assertEqual(corpo["allowed_mentions"]["users"], [CRIADOR_ID])
        self.assertEqual(await self.memoria.lembretes_vencidos(), [])

    async def test_resume_lembra_e_apaga(self):
        await self.falar("Roxy, curto Valorant", "Boa.", autor=self.gerente)
        await self.falar("Roxy, bora marcar torneio de Valorant", "Bora.", autor=self.gerente)
        fatos = [{"pessoa": 1, "fato": "Gosta de Valorant."}, {"pessoa": 1, "fato": "Tem depressão."}]
        self.respostas = [json.dumps({"resumo": "Bia combinou um torneio de Valorant.", "fatos": fatos})]
        self.pedidos.clear()
        with patch("roxybot.ia.memoria.time.time", return_value=time.time() + 3600):
            await self.cog._resumir_conversas()
            await self.cog._resumir_conversas()
        self.assertEqual([p["model"] for p in self.pedidos], [MODELO_LEVE])
        self.assertEqual([texto for _, texto in await self.memoria.fatos(1, 8)], ["Gosta de Valorant."])
        await self.falar("Roxy, e aquele torneio?", "Lembro!", autor=self.gerente)
        self.assertIn("Bia combinou um torneio", str(self.pedidos[0]["input"][-1]))
        await self.memoria.esquecer_pessoa(1, 8)
        self.assertEqual(await self.memoria.resumos(GERENCIA, "torneio", recentes=5, parecidos=5), [])
        self.assertEqual(await self.memoria.falas_recentes(GERENCIA, desde=0, limite=9), [])

    async def test_memoria_desligada_nao_guarda(self):
        await self.memoria.definir_memoria(1, 8, False)
        guardar = [chamada("lembrar", fato="Gosta de xadrez.", substitui=None)]
        await self.falar("Roxy, lembra que curto xadrez", guardar, "Não posso.", autor=self.gerente)
        self.assertIn("Recusado", self.pedidos[1]["input"][-1]["output"])
        with patch("roxybot.ia.memoria.time.time", return_value=time.time() + 3600):
            self.assertEqual(await self.memoria.para_resumir(), [])

    async def test_ver_servidor_responde_todo_assunto(self):
        for assunto in ("geral", "canais", "cargos", "boosters", "eventos", "calls", "pedidos", "parcerias", "relatorio", "ficha", "membro"):
            with self.subTest(assunto):
                pedir = [chamada("consultar", assunto=assunto, alvo="bia")]
                await self.falar("Roxy, como tá o servidor?", pedir, "Tá bem.")
                saida = self.pedidos[1]["input"][-1]["output"]
                self.assertNotIn("Falhou", saida)
        self.assertIn("Bia", saida)

    async def test_desligar_e_so_dos_chefes(self):
        envios = await self.usar("!roxy-ia desligar", self.gerente, canal=GERENCIA)
        self.assertIn("Isso é só com", str(envios[0][2]))
        await self.usar("!roxy-ia desligar", canal=GERENCIA)
        self.assertEqual(await self.falar("Roxy, tudo bem?"), [])
        await self.usar("!roxy-ia ligar", canal=GERENCIA)
        self.assertEqual(await self.falar("Roxy, tudo bem?", "Voltei."), ["Voltei."])

    async def test_junta_mensagens_seguidas(self):
        conversa.JUNTAR = 0.05
        tarefas = [asyncio.create_task(self.falar("Roxy, vc", "Junto."))]
        await asyncio.sleep(0.01)
        dados = self._mensagem(GERENCIA, "roxy viu o jogo?", self.dono)
        outra = discord.Message(state=self.bot._connection, channel=self.servidor.get_channel(GERENCIA), data=dados)
        outra.author = self.dono
        tarefas.append(asyncio.create_task(self.cog.on_message(outra)))
        await asyncio.gather(*tarefas)
        self.assertEqual(len(self.pedidos), 1)
        self.assertIn("Roxy, vc\nroxy viu o jogo?", str(self.pedidos[0]["input"][-1]["content"][0]["text"]))


    async def test_menciona_so_quem_foi_pedido(self):
        pedir = [chamada("mencionar", pessoas=["bia"], cargos=[])]
        await self.falar("Roxy, chama a Bia aqui", pedir, "<@8>, tão te chamando, larga o <@6>!", autor=self.gerente)
        self.assertIn("escreva <@8>", self.pedidos[1]["input"][-1]["output"])
        permitido = self.enviadas[0][2]["allowed_mentions"]
        self.assertEqual((permitido["users"], permitido["parse"]), ([8], []))
        # Sem a ferramenta, o código aparece na mensagem mas não notifica ninguém.
        await self.falar("Roxy, tudo bem?", "Fala com <@8> e @everyone")
        self.assertNotIn("users", self.enviadas[0][2]["allowed_mentions"])
        await self.falar("Roxy, me marca", [chamada("mencionar", pessoas=["eu"], cargos=[])], "Tó.")
        self.assertEqual(self.enviadas[0][2]["allowed_mentions"]["users"], [CRIADOR_ID])

    async def test_mencao_com_duvida_ou_exagero(self):
        for id_, nome in ((20, "Lucas A"), (21, "Lucas B"), *((30 + i, f"Pessoa{i}") for i in range(7))):
            self.membro(id_, nome)
        await self.falar("Roxy, chama o Lucas", [chamada("mencionar", pessoas=["Lucas"], cargos=[])], "Qual?")
        self.assertIn("mais de uma pessoa", self.pedidos[1]["input"][-1]["output"])
        todos = [chamada("mencionar", pessoas=[f"Pessoa{i}" for i in range(7)], cargos=[])]
        await self.falar("Roxy, chama geral", todos, "Aí.")
        self.assertEqual(len(self.enviadas[0][2]["allowed_mentions"]["users"]), 5)
        cargo = [chamada("mencionar", pessoas=[], cargos=["Equipe"])]
        await self.falar("Roxy, chama a equipe", cargo, "Não rola.", autor=self.gerente)
        self.assertIn("só Sants e Queiroz", self.pedidos[1]["input"][-1]["output"])

    async def test_pedido_de_moderacao_pela_conversa(self):
        dados = {"medida": "castigar", "pessoa": "Bia", "motivo": "Enviou spam no chat.", "minutos": 60}
        await self.falar("Roxy, castiga a Bia por 1h, spam", [chamada("pedir_moderacao", **dados)], "Pedido aberto.")
        self.assertIn("Pedido #1 aberto", self.pedidos[1]["input"][-1]["output"])
        self.assertIn("roxy:mod:confirmar:1", str(self.enviadas[0][2]))
        for assunto, alvo in (("ficha", "bia"), ("pedidos", None), ("relatorio", "7 dias")):
            await self.falar("Roxy, me mostra", [chamada("consultar", assunto=assunto, alvo=alvo)], "Tá aí.")
            self.assertNotIn("Falhou", self.pedidos[1]["input"][-1]["output"])

    async def test_sotaque_troca_so_com_os_chefes(self):
        await self.falar("Roxy, tudo bem?", "Oi.")
        self.assertIn("SOTAQUE DE AGORA", self.nota())
        trocar = [chamada("mudar_sotaque", sotaque="baiano", intensidade="forte")]
        await self.falar("Roxy, fala baiano", trocar, "Quem é você?", autor=self.gerente)
        self.assertIn("Recusado", self.pedidos[1]["input"][-1]["output"])
        await self.falar("Roxy, fala baiano", trocar, "Oxe!")
        await self.falar("Roxy, tudo bem?", "Colé!", autor=self.gerente)
        self.assertIn("Baiano", self.nota())
        self.assertIn("Carregado", self.nota())
        self.assertIn("Isso é só com", str((await self.usar("!sotaque mineiro", self.gerente, canal=GERENCIA))[0][2]))
        self.assertIn("Gaúcho, intensidade leve", str((await self.usar("!sotaque gaúcho leve", canal=GERENCIA))[0][2]))
        self.assertIn("Sul-mato", str((await self.usar("!sotaque mato grosso do sul", canal=GERENCIA))[0][2]))
        self.assertIn("não conheço", str((await self.usar("!sotaque klingon", canal=GERENCIA))[0][2]))
        await self.usar("!sotaque normal", canal=GERENCIA)
        await self.falar("Roxy, tudo bem?", "Oi.")
        self.assertIn("Sotaque: nenhum", self.nota())

    async def test_sorteio_e_de_verdade(self):
        pedir = [chamada("sortear", entre="opcoes", opcoes=["cara", "coroa"], cargo=None, quantidade=1)]
        saidas = set()
        for _ in range(40):
            await self.falar("Roxy, cara ou coroa?", pedir, "Tcharam.")
            saidas.add(self.pedidos[1]["input"][-1]["output"])
        self.assertEqual(len(saidas), 2)
        for entre in ("membros", "boosters", "call", "cargo"):
            pedir = [chamada("sortear", entre=entre, opcoes=[], cargo="x", quantidade=2)]
            await self.falar("Roxy, sorteia", pedir, "Foi.")
            self.assertNotIn("Falhou", self.pedidos[1]["input"][-1]["output"])

    async def test_lembrete_para_outra_pessoa(self):
        pedir = [chamada("criar_lembrete", texto="abrir a call", para="Bia", em_minutos=5, quando=None)]
        await self.falar("Roxy, lembra a Bia de abrir a call", pedir, "Marcado.")
        with patch("roxybot.ia.memoria.time.time", return_value=time.time() + 600):
            self.assertEqual([item.user_id for item in await self.memoria.lembretes_vencidos()], [8])


class NomesTest(TestCase):
    def test_reconhece_nomes_enfeitados_e_com_erro(self):
        pessoas = {"✦ 𝓑𝓲𝓪 ✦": "bia", "Queiroz": "queiros", "João Pedro": "joao", "Mariana": "marian"}
        membros = [Mock(display_name=nome, global_name=None) for nome in pessoas]
        for membro in membros:
            membro.name = "x"
        servidor = Mock(members=membros)
        for membro, busca in zip(membros, pessoas.values(), strict=True):
            self.assertEqual(achar_membros(servidor, busca), [membro], busca)
        self.assertEqual(achar_membros(servidor, "ana"), [])

    def test_todo_estado_tem_sotaque(self):
        siglas = "ac al ap am ba ce df es go ma mt ms mg pa pb pr pe pi rj rn rs ro rr sc sp se to".split()
        self.assertEqual(len({sotaques.achar(sigla) for sigla in siglas} - {None}), 27)


class TextoTest(TestCase):
    def test_divide_sem_quebrar_codigo(self):
        texto = "Olha:\n```python\n" + "print('oi')\n" * 700 + "```\nfim"
        partes = dividir(texto)
        self.assertGreater(len(partes), 1)
        for parte in partes:
            self.assertLessEqual(len(parte), 4000)
            self.assertEqual(parte.count("```") % 2, 0)

    def test_filtro_de_privacidade(self):
        for texto in ("O CPF é 123", "Mora no endereço tal", "Contato: a@b.com", "Número 11987654321"):
            self.assertTrue(e_privado(texto), texto)
        for texto in ("Gosta de Minecraft", "Prefere ser chamado de Dan", "Está criando um bot"):
            self.assertFalse(e_privado(texto), texto)
