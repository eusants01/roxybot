"""Depois da aprovação: texto, banner, publicação no canal de parceiros e fechamento do ticket."""

import asyncio
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, Mock

import discord
from base import GERENCIA, PARCEIROS, SOLICITACOES, TEXTOS, chamada, erro
from test_parcerias import TICKET, convite
from test_parcerias import ParceriasTest as Base

from roxybot.models import Divulgacao, Parceria
from roxybot.parcerias.cartoes import cartao_conferir, cartao_parceiro
from roxybot.parcerias.divulgacao import CONFERIR, DEVOLVIDA, MAX_TEXTO, PUBLICADA, limpar
from roxybot.parcerias.propostas import APROVADA

TEXTO = "🎮 **Clube dos Gamers**\nCampeonatos toda semana e gente boa!\nhttps://discord.gg/gamers"
BOM = json.dumps({"adequado": True, "viu_banner": True, "motivos": []})
RUIM = json.dumps({"adequado": False, "viu_banner": True, "motivos": ["O banner anuncia apostas."]})
CEGA = json.dumps({"adequado": True, "viu_banner": False, "motivos": []})


def anexo(nome="banner.png", tipo="image/png", tamanho=5000):
    url = f"https://cdn.discordapp.com/attachments/1/2/{nome}"
    return {"id": "555", "filename": nome, "size": tamanho, "url": url, "proxy_url": url, "content_type": tipo}


class DivulgacaoTest(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.bot.http.get_from_cdn = AsyncMock(return_value=b"imagem")
        self.divulgacoes = self.parcerias.divulgacoes
        await self.abrir("Oi!")
        await self.aprovar("Parabéns! Me manda o texto e um banner?")

    async def aprovar(self, *respostas):
        self.respostas = list(respostas)
        self.enviadas.clear()
        self.pedidos.clear()
        await self.parcerias.decidir(self.clique(self.dono), 1, True, "")
        await asyncio.gather(*self.parcerias._tarefas)

    async def mandar(self, texto, *respostas, anexos=(), autor=None):
        """Mensagem no ticket, com anexos. Devolve o número que a Roxy vê."""
        self.respostas = list(respostas)
        self.pedidos.clear()
        self.enviadas.clear()
        autor = autor or self.visitante
        dados = self._mensagem(TICKET, texto, autor)
        dados["attachments"] = list(anexos)
        mensagem = discord.Message(state=self.bot._connection, channel=self.servidor.get_channel(TICKET), data=dados)
        mensagem.author = autor
        await self.parcerias.on_message(mensagem)
        self.assertEqual(self.respostas, [])

    def enviar(self, *mensagens, banner=None, comeca="", termina=""):
        dados = {"mensagens": mensagens, "banner": banner, "comeca_com": comeca, "termina_com": termina}
        return [chamada("enviar_divulgacao", **dados)]

    def proxima(self):
        return sum(m["channel_id"] == str(TICKET) for m in self.salvas.values()) + 1

    async def test_aprovou_ela_pede_o_texto(self):
        self.assertIn("topou a parceria", self.em(TICKET)[0])
        self.assertIn("Me manda o texto", self.em(TICKET)[1])
        nota = self.pedidos[0]["input"][-1]["content"]
        self.assertIn("Aprovada", nota)
        self.assertIn("falta o texto", nota)
        self.assertNotIn("primeira mensagem", nota)

    async def liberar(self, id_, quem=None):
        clique = self.clique(quem or self.equipe)
        await self.parcerias.apertou(clique, "publicar", id_)
        return self.dito(clique)

    async def test_equipe_libera_ela_publica_e_fecha_o_ticket(self):
        n = self.proxima()
        await self.mandar(TEXTO + "\n||@everyone||", self.enviar(n, banner=n), BOM, "A equipe já vai ver!", anexos=[anexo()])
        # Ela enxerga a imagem na conversa e na conferência.
        fala = self.pedidos[0]["input"][-2]["content"]
        self.assertIn(f"[M{n}] [Visitante]", fala[0]["text"])
        self.assertEqual([p["type"] for p in fala], ["input_text", "input_image"])
        self.assertIn("banner.png", self.pedidos[1]["input"][0]["content"][1]["image_url"])
        # Mesmo sem problema nenhum, só sai depois que a equipe libera.
        self.assertEqual(self.em(PARCEIROS) + self.em(GERENCIA), [])
        _, _, corpo, arquivos = next(envio for envio in self.enviadas if envio[1] == TEXTOS)
        self.assertEqual(arquivos, ["banner.png"])
        self.assertEqual(len(corpo["allowed_mentions"]["users"]), 2)
        for trecho in ("não achei problema", "Campeonatos toda semana", "roxy:parceria:publicar:1", "roxy:parceria:devolver:1"):
            self.assertIn(trecho, str(corpo["components"]))
        self.assertIn(f"/channels/1/{TEXTOS}/", self.em(SOLICITACOES, "edita")[-1])

        self.enviadas.clear()
        self.assertIn("botão é da equipe", await self.liberar(1, self.visitante))
        self.assertIn("Publicado", await self.liberar(1))
        acao, _, corpo, arquivos = next(envio for envio in self.enviadas if envio[1] == PARCEIROS)
        self.assertEqual((acao, arquivos), ("envia", ["banner.png"]))
        publicado = str(corpo["components"])
        for trecho in ("Campeonatos toda semana", "attachment://banner.png", "https://discord.gg/gamers", "Entrar no servidor"):
            self.assertIn(trecho, publicado)
        self.assertNotIn("everyone", publicado)
        self.assertEqual(corpo["allowed_mentions"]["parse"], [])
        self.assertIn("Publicada por", self.em(TEXTOS, "edita")[-1])
        # Fechou: aviso com link, cartão de encerrado, conversa guardada e nada depois disso.
        ticket = self.em(TICKET)
        self.assertEqual(len(ticket), 2)
        self.assertIn(f"/channels/1/{PARCEIROS}/", ticket[0])
        self.assertIn("Atendimento concluído", ticket[1])
        self.assertIn(["parceria-1.txt"], [envio[3] for envio in self.enviadas if envio[1] == SOLICITACOES])
        parceria = await self.propostas.buscar(1)
        self.assertEqual((parceria.etapa, parceria.aberta), (APROVADA, False))
        self.assertEqual((await self.divulgacoes.atual(1)).situacao, PUBLICADA)
        self.assertIn(f"/channels/1/{PARCEIROS}/", self.em(SOLICITACOES, "edita")[-1])
        self.assertIn("já foi resolvida", await self.liberar(1, self.dono))
        self.assertEqual(len(self.em(PARCEIROS)), 1)

    async def test_texto_em_varias_mensagens_e_arquivo(self):
        self.bot.http.get_from_cdn = AsyncMock(return_value="Somos de RPG e temos mesas abertas.".encode())
        n = self.proxima()
        await self.mandar("Aqui vai o texto: " + TEXTO, "Tem mais?")
        arquivo = anexo("message.txt", "text/plain; charset=utf-8", 300)
        await self.mandar("", self.enviar(n, n + 2, comeca="🎮"), BOM, "Enviado!", anexos=[arquivo])
        previa = self.em(TEXTOS)[0]
        self.assertIn("mesas abertas", previa)
        self.assertNotIn("Aqui vai", previa)

    async def test_versao_nova_toma_o_lugar_da_antiga(self):
        n = self.proxima()
        await self.mandar(TEXTO, self.enviar(n), BOM, "Enviado!")
        await self.mandar(TEXTO + "\nCorrigido", self.enviar(n + 2), BOM, "Troquei!")
        self.assertIn("versão mais nova", self.em(TEXTOS, "edita")[0])
        self.assertIn("já foi resolvida", await self.liberar(1))
        self.assertIn("Publicado", await self.liberar(2))
        self.assertIn("Corrigido", self.em(PARCEIROS)[0])

    async def test_antes_da_aprovacao_nada_sai(self):
        await self.propostas.atualizar(1, etapa="equipe")
        n = self.proxima()
        await self.mandar(TEXTO, self.enviar(n), "A equipe ainda vai decidir!")
        self.assertIn("ainda não aprovou", self.pedidos[1]["input"][-1]["output"])
        self.assertEqual(self.em(TEXTOS), [])

    async def test_equipe_pede_ajuste(self):
        n = self.proxima()
        await self.mandar(TEXTO, self.enviar(n), RUIM, "Estão olhando!")
        clique = self.clique(self.equipe)
        await self.parcerias.devolver_divulgacao(clique, 1, "Troque o banner.")
        self.assertIn("Troque o banner", self.em(TICKET)[-1])
        self.assertEqual((await self.divulgacoes.buscar(1)).situacao, DEVOLVIDA)
        self.assertIn("Ajuste pedido", self.em(TEXTOS, "edita")[0])
        await self.mandar(TEXTO + "\nVersão nova", self.enviar(n + 3), BOM, "Enviado!")
        self.assertIn("Versão nova", self.em(TEXTOS, "envia")[0])

    async def test_alertas_aparecem_na_previa_e_nao_no_ticket(self):
        casos = {
            "impróprio": (TEXTO + ".", RUIM, None, "anuncia apostas"),
            "sem ver a imagem": (TEXTO, CEGA, None, "Não consegui abrir o banner"),
            "ia fora do ar": (TEXTO + "!", erro(500, "x"), None, "A IA falhou"),
            "golpe": (TEXTO + "\nhttps://dlscord.gg/nitro", BOM, None, "Link perigoso"),
            "outro servidor": (TEXTO + "?", BOM, convite(5 * 10**17), "não é do servidor que vocês aprovaram"),
        }
        for nome, (texto, revisao, outro, motivo) in casos.items():
            with self.subTest(nome):
                if outro:
                    self.convites.return_value = outro
                n = self.proxima()
                await self.mandar(texto, self.enviar(n, banner=n), revisao, "Estão olhando!", anexos=[anexo()])
                previa = self.em(TEXTOS, "envia")[0]
                self.assertIn(motivo, previa)
                # Em bloco, para o link suspeito não ficar clicável.
                self.assertIn("```", previa)
                self.assertNotIn(motivo, "".join(self.em(TICKET)))
                self.assertEqual((await self.divulgacoes.atual(1)).situacao, CONFERIR)

    async def test_convite_vencido_volta_para_a_pessoa(self):
        self.convites.side_effect = discord.NotFound(Mock(status=404, reason="x"), "x")
        n = self.proxima()
        await self.mandar(TEXTO, self.enviar(n), "Esse convite venceu, manda outro?")
        self.assertIn("não funciona", self.pedidos[1]["input"][-1]["output"])
        self.assertIsNone(await self.divulgacoes.atual(1))

    async def test_sem_permissao_no_canal_avisa_a_equipe(self):
        enviar = self.bot.http.send_message

        async def recusar(canal, *, params):
            if canal == PARCEIROS:
                raise discord.Forbidden(Mock(status=403, reason="x"), "x")
            return await enviar(canal, params=params)

        self.bot.http.send_message = recusar
        n = self.proxima()
        await self.mandar(TEXTO, self.enviar(n), BOM, "Enviado!")
        self.assertIn("não me deixou publicar", await self.liberar(1))
        self.assertTrue((await self.propostas.buscar(1)).aberta)
        # A versão continua valendo: resolvida a permissão, é só tocar de novo.
        self.bot.http.send_message = enviar
        self.assertIn("Publicado", await self.liberar(1))

    async def test_cuida_do_texto_mesmo_com_a_equipe_no_ticket(self):
        await self.mandar("Bem-vinda!", autor=self.equipe)
        await self.mandar("obrigada!")
        self.assertEqual(self.pedidos, [])
        n = self.proxima()
        await self.mandar(TEXTO, self.enviar(n), BOM, "Enviado!")
        self.assertEqual(len(self.em(TEXTOS)), 1)

    async def test_sem_ia_pede_o_texto_e_chama_a_equipe_uma_vez(self):
        self.respostas = [erro(401, "invalid_api_key")] * 2
        self.enviadas.clear()
        await self.parcerias._falar(self.servidor.get_channel(TICKET), 1)
        await self.parcerias._falar(self.servidor.get_channel(TICKET), 1)
        self.assertEqual(len(self.em(TICKET)), 1)
        self.assertEqual(len(self.em(SOLICITACOES)), 1)


# Os testes herdados já rodam em test_parcerias.py.
for nome in [nome for nome in dir(Base) if nome.startswith("test_")]:
    setattr(DivulgacaoTest, nome, None)
del Base


class TextoTest(TestCase):
    def test_limpar(self):
        cliente = SimpleNamespace(get_emoji=lambda id_: id_ == 1)
        casos = {
            f"segue:\n```\n{TEXTO}\n```\nobrigada": TEXTO,
            f"{TEXTO}\n\n\n\n@everyone <@&123> || @here ||": TEXTO,
            "<:a:1>Entre <a:b:2>já": "<:a:1>Entre já",
        }
        for texto, esperado in casos.items():
            self.assertEqual(limpar(cliente, texto), esperado)
        self.assertEqual(limpar(cliente, "oi, segue: Venha jogar! pode postar?", "Venha", "jogar!"), "Venha jogar!")

    def test_texto_maximo_cabe_nos_cartoes(self):
        dados = json.dumps({"comunidade": "*" * 80})
        parceria = Parceria(id=10**6, user_id=10**18, channel_id=10**18, dados=dados)
        divulgacao = Divulgacao(id=10**6, texto="x" * MAX_TEXTO, link="https://discord.gg/gamers")
        for view in (cartao_parceiro(parceria, divulgacao, None), cartao_conferir(parceria, divulgacao, ["y" * 180] * 8, None)):
            self.assertLess(view.content_length(), 4000)
