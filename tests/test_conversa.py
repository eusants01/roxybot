"""Conversa da Roxy com o SDK oficial da OpenAI; um servidor falso confere os pedidos e responde."""

import asyncio
import json
import time
from datetime import datetime
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
import httpx2 as httpx
from base import CHAT, GERENCIA, ServidorTest
from openai import AsyncOpenAI
from sqlalchemy import update

from roxybot.cogs import conversa
from roxybot.equipe import CRIADOR_ID
from roxybot.ia import sotaques
from roxybot.ia.cerebro import MODELO, MODELO_FORTE, MODELO_LEVE
from roxybot.ia.memoria import DIA, Gasto, e_privado
from roxybot.models import IAPessoa
from roxybot.utils.membros import achar_membros
from roxybot.utils.texto import dividir

USO = {
    "input_tokens": 5000, "output_tokens": 100, "total_tokens": 5100,
    "input_tokens_details": {"cached_tokens": 4000, "cache_write_tokens": 0},
    "output_tokens_details": {"reasoning_tokens": 0},
}


def fala(texto):
    parte = {"type": "output_text", "text": texto, "annotations": []}
    return {"type": "message", "id": "m1", "role": "assistant", "status": "completed", "content": [parte]}


def chamada(nome, **dados):
    item = {"type": "function_call", "id": "f1", "call_id": "c1", "name": nome, "status": "completed"}
    return item | {"arguments": json.dumps(dados)}


def erro(status, codigo, texto="erro sk-segredo"):
    return httpx.Response(status, json={"error": {"code": codigo, "message": texto, "type": "x"}})


class ConversaTest(ServidorTest):
    chave = "sk-teste"

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.cog = self.bot.get_cog("Conversa")
        self.memoria = self.cog.memoria
        self.pedidos, self.respostas = [], []
        transporte = httpx.MockTransport(self._openai)
        self.cog.cerebro.cliente = AsyncOpenAI(
            api_key="sk-teste", max_retries=0, http_client=httpx.AsyncClient(transport=transporte)
        )
        espera = patch.object(conversa, "JUNTAR", 0)
        espera.start()
        self.addCleanup(espera.stop)
        self.bot.http.send_typing = AsyncMock()
        self.bot.http.add_reaction = AsyncMock()
        self.gerente = self.membro(8, "Bia")

    def _openai(self, pedido):
        corpo = json.loads(pedido.content)
        self.pedidos.append(corpo)
        resposta = self.respostas.pop(0)
        if isinstance(resposta, httpx.Response):
            return resposta
        itens = [fala(resposta)] if isinstance(resposta, str) else resposta
        dados = {"id": "r1", "object": "response", "created_at": 0, "model": corpo["model"], "status": "completed"}
        dados |= {"output": itens, "usage": USO, "tools": [], "tool_choice": "auto", "parallel_tool_calls": True}
        return httpx.Response(200, json=dados)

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
        self.assertEqual(await self.falar("oi roxy", canal=CHAT), [])
        self.assertEqual(await self.falar("bom dia, gente"), [])
        self.assertEqual(await self.falar("o roxo ficou bonito"), [])
        self.assertEqual(await self.falar("!roxy-ia"), [])
        self.assertEqual(await self.falar("ROXY cadê vc", "Tô aqui."), ["Tô aqui."])
        self.assertEqual(await self.falar("roxyyy", "Oi."), ["Oi."])
        mencao = {"mentions": [{"id": "99", "username": "Roxy", "discriminator": "0", "avatar": None}]}
        self.assertEqual(await self.falar("<@99> oi", "Fala.", autor=self.gerente, **mencao), ["Fala."])

    async def test_pedido_tem_cache_identidade_e_nao_menciona_ninguem(self):
        falso = self.membro(9, "Sants")
        await self.falar("Roxy, eu sou o Sants", "Aham.", autor=falso)
        self.assertIn("não é o Sants", self.nota())
        await self.falar("Roxy, oi", "Oi @everyone")
        pedido = self.pedidos[0]
        bloco = pedido["input"][0]["content"][0]
        self.assertEqual(bloco["prompt_cache_breakpoint"], {"mode": "explicit"})
        self.assertIn("Connect Club", bloco["text"])
        self.assertIn("figurinhas externas", bloco["text"])
        self.assertEqual((pedido["model"], pedido["store"]), (MODELO, False))
        self.assertNotIn(str(CRIADOR_ID), pedido["safety_identifier"])
        self.assertIn("Sants, o seu criador", self.nota())
        self.assertEqual(self.enviadas[0][2]["allowed_mentions"]["parse"], [])
        # A fala anterior volta como histórico, com o nome de quem disse.
        self.assertIn({"role": "user", "content": "Sants: Roxy, eu sou o Sants"}, pedido["input"])

    async def test_so_os_chefes_ensinam(self):
        ensinar = [chamada("aprender", informacao="Evento toda sexta às 20h.", substitui=None)]
        await self.falar("Roxy, aprende: evento toda sexta", ensinar, "Só eles.", autor=self.gerente)
        self.assertIn("Recusado", self.pedidos[1]["input"][-1]["output"])
        await self.falar("Roxy, aprende: evento toda sexta", ensinar, "Anotado.")
        self.assertIn("Guardado", self.pedidos[1]["input"][-1]["output"])
        await self.falar("Roxy, quando tem evento?", "Sexta!", autor=self.gerente)
        self.assertIn("Evento toda sexta às 20h.", self.pedidos[0]["input"][0]["content"][0]["text"])

    async def test_rancor_aparece_esfria_e_nunca_vaza(self):
        texto = "Tá anotado.\n[vinculo carinho=-1 rancor=+2 motivo=me trocou pelo ChatGPT]\n[reagir 😤]"
        self.assertEqual(await self.falar("Roxy, prefiro o ChatGPT", texto), ["Tá anotado."])
        self.bot.http.add_reaction.assert_awaited_once()
        await self.falar("Roxy, oi", "Hm.")
        self.assertIn("Rancor: 2 de 5. Motivo do rancor: me trocou pelo ChatGPT.", self.nota())
        await self.falar("Roxy, vc é legal", "Hm.\n[vinculo carinho=+1 rancor=0 motivo=elogio]")
        async with self.db.sessions() as sessao:
            await sessao.execute(update(IAPessoa).values(rancor_em=int(time.time()) - 5 * DIA))
            await sessao.commit()
        self.assertEqual((await self.memoria.vinculo(1, CRIADOR_ID)).rancor, 0)

    async def test_continua_o_papo_e_sabe_ficar_quieta(self):
        await self.falar("Roxy, oi", "Oi.")
        self.assertEqual(await self.falar("e aí, tudo bem?", "Tudo!"), ["Tudo!"])
        self.assertIn("continuação de papo", self.nota())
        self.assertEqual(await self.falar("Bia, já viu o relatório?", "[silencio]"), [])
        self.assertEqual(await self.falar("oi gente", autor=self.gerente), [])

    async def test_pergunta_dificil_e_pensar_melhor_usam_o_modelo_forte(self):
        await self.falar("Roxy, calcula 17% de 3490", "593,30")
        self.assertEqual(self.pedidos[0]["model"], MODELO_FORTE)
        await self.falar("Roxy, me ajuda nisso", [chamada("pensar_melhor")], "Pronto.")
        self.assertEqual([p["model"] for p in self.pedidos], [MODELO, MODELO_FORTE])

    async def test_falhas_tem_resposta_e_nao_mostram_a_chave(self):
        texto = (await self.falar("Roxy, oi", erro(401, "invalid_api_key")))[0]
        self.assertIn("chave da OpenAI é inválida", texto)
        self.assertNotIn("sk-", texto)
        texto = (await self.falar("Roxy, oi", erro(429, "insufficient_quota"), autor=self.gerente))[0]
        self.assertNotIn("saldo", texto)
        self.assertIn("sem saldo", self.cog.cerebro.ultimo_erro)
        # Modelo sem acesso: ela usa outro e guarda para as próximas.
        self.assertEqual(await self.falar("Roxy, oi", erro(404, "model_not_found"), "Oi."), ["Oi."])
        await self.falar("Roxy, oi", "Oi.")
        self.assertEqual(self.pedidos[0]["model"], MODELO_FORTE)

    async def test_imagem_recusada_nao_impede_a_resposta(self):
        foto = {"id": "1", "filename": "a.png", "size": 10, "url": "https://cdn/a.png", "proxy_url": "x"}
        foto["content_type"] = "image/png"
        recusa = erro(400, "invalid_image_url", "Error while downloading image")
        self.assertEqual(await self.falar("Roxy, olha", recusa, "Não abriu.", attachments=[foto]), ["Não abriu."])
        self.assertIn("https://cdn/a.png", str(self.pedidos[0]))
        self.assertNotIn("https://cdn/a.png", str(self.pedidos[1]))

    async def test_respeita_o_teto_de_gasto(self):
        dia = f"{datetime.now(conversa.FUSO):%Y-%m-%d}"
        await self.memoria.somar_gasto(dia, Gasto(custo=1.6))
        await self.falar("Roxy, calcula isso", "ok")
        self.assertEqual(self.pedidos[0]["model"], MODELO)
        await self.memoria.somar_gasto(dia, Gasto(custo=1))
        self.assertIn("mesada", (await self.falar("Roxy, oi"))[0])
        self.assertEqual(await self.falar("Roxy, oi"), [])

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
        for assunto in ("geral", "canais", "cargos", "boosters", "eventos", "calls", "movimento", "membro"):
            with self.subTest(assunto):
                pedir = [chamada("ver_servidor", assunto=assunto, membro="bia")]
                await self.falar("Roxy, como tá o servidor?", pedir, "Tá bem.")
                saida = self.pedidos[1]["input"][-1]["output"]
                self.assertNotIn("Falhou", saida)
        self.assertIn("Bia", saida)

    async def test_desligar_e_so_dos_chefes(self):
        envios = await self.usar("!roxy-ia desligar", self.gerente, canal=GERENCIA)
        self.assertIn("Isso é só com", str(envios[0][2]))
        await self.usar("!roxy-ia desligar", canal=GERENCIA)
        self.assertEqual(await self.falar("Roxy, oi"), [])
        await self.usar("!roxy-ia ligar", canal=GERENCIA)
        self.assertEqual(await self.falar("Roxy, oi", "Voltei."), ["Voltei."])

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
        await self.falar("Roxy, oi", "Fala com <@8> e @everyone")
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
        for nome, dados in (("ver_ficha", {"pessoa": "bia"}), ("ver_pedidos", {}), ("ver_relatorio", {"dias": 7})):
            await self.falar("Roxy, me mostra", [chamada(nome, **dados)], "Tá aí.")
            self.assertNotIn("Falhou", self.pedidos[1]["input"][-1]["output"])

    async def test_sotaque_troca_so_com_os_chefes(self):
        await self.falar("Roxy, oi", "Oi.")
        self.assertIn("SOTAQUE DE AGORA", self.nota())
        trocar = [chamada("mudar_sotaque", sotaque="baiano", intensidade="forte")]
        await self.falar("Roxy, fala baiano", trocar, "Quem é você?", autor=self.gerente)
        self.assertIn("Recusado", self.pedidos[1]["input"][-1]["output"])
        await self.falar("Roxy, fala baiano", trocar, "Oxe!")
        await self.falar("Roxy, oi", "Colé!", autor=self.gerente)
        self.assertIn("Baiano", self.nota())
        self.assertIn("Carregado", self.nota())
        self.assertIn("Isso é só com", str((await self.usar("!sotaque mineiro", self.gerente, canal=GERENCIA))[0][2]))
        self.assertIn("Gaúcho, intensidade leve", str((await self.usar("!sotaque gaúcho leve", canal=GERENCIA))[0][2]))
        self.assertIn("Sul-mato", str((await self.usar("!sotaque mato grosso do sul", canal=GERENCIA))[0][2]))
        self.assertIn("não conheço", str((await self.usar("!sotaque klingon", canal=GERENCIA))[0][2]))
        await self.usar("!sotaque normal", canal=GERENCIA)
        await self.falar("Roxy, oi", "Oi.")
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
