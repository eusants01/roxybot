"""Storeclub, do pedido ao registro da venda, e quem pode mexer nos cupons."""

import asyncio
import time
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
from base import AVALIACOES, CARGO_MOD, CHAT, GERENCIA, LOJA, NOVO, PROMOCOES, VENDAS, ServidorTest
from sqlalchemy import update

from roxybot.cogs import storeclub
from roxybot.equipe import DONO_ID
from roxybot.loja.banco import ABERTO, CANCELADO, CONCLUIDO
from roxybot.loja.cartoes import FormularioCompra, FormularioConfirmar, FormularioCupom, lista_de_produtos
from roxybot.loja.dinheiro import com_desconto, ler_reais, reais
from roxybot.loja.equipe import CARGO_CHEFE_VENDAS_ID, CARGO_VENDEDOR_ID
from roxybot.models import LojaCupom, LojaPedido, LojaProduto


class DinheiroTest(TestCase):
    def test_le_e_escreve_valores(self):
        casos = {"20": 2000, "R$ 1.234,50": 123450, "1234.5": 123450, "25,9": 2590, "1.000": 100000, "0,05": 5, "0": 0}
        for texto, centavos in casos.items():
            self.assertEqual(ler_reais(texto), centavos, texto)
        for ruim in ("", "abc", "-5", "1,2,3", "99999999", "1e3", "10%"):
            self.assertIsNone(ler_reais(ruim), ruim)
        self.assertEqual(reais(123450), "R$ 1.234,50")
        self.assertEqual([com_desconto(2000, 5), com_desconto(999, 50), com_desconto(500, 100)], [1900, 499, 0])


class LojaTest(ServidorTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.cog = self.bot.get_cog("Storeclub")
        self.loja = self.cog.loja
        # Por padrão, os canais são abertos a todos.
        self.servidor.default_role._permissions = discord.Permissions(view_channel=True).value
        self.queiroz = self.membro(DONO_ID, "Queiroz")
        self.chefe = self.membro(50, "Bel", cargos=(CARGO_CHEFE_VENDAS_ID,))
        self.vendedor = self.membro(51, "Téo", cargos=(CARGO_VENDEDOR_ID,))
        self.mod = self.membro(52, "Mod", cargos=(CARGO_MOD,))
        self.lia = self.membro(77, "Lia")
        await self.loja.criar_primeiro_cupom(1, "STORECLUB5", 5)

    async def comprar(self, quem=None, escolha="outro", detalhes="Cargo roxo", cupom=""):
        interacao = self.clique(quem or self.lia)
        await self.cog.criar_pedido(interacao, escolha=escolha, detalhes=detalhes, cupom=cupom)
        return self.dito(interacao)

    async def tocar(self, quem, acao, id_=0):
        interacao = self.clique(quem)
        await self.cog.apertou(interacao, acao, id_)
        return interacao

    async def vender(self, id_, valor="20", quem=None):
        interacao = self.clique(quem or self.vendedor)
        await self.cog.confirmar(interacao, id_, valor)
        return self.dito(interacao)

    async def novo_cupom(self, codigo="VERAO10", desconto="10", limite="", dias="", publico=True, quem=None):
        interacao = self.clique(quem or self.chefe)
        await self.cog.salvar_cupom(interacao, codigo, desconto, limite, dias, publico)
        return self.dito(interacao)

    def fechar_canais(self):
        """Como no servidor de verdade: os membros não veem os canais internos."""
        for canal in (VENDAS, GERENCIA):
            negar = discord.PermissionOverwrite(view_channel=False)
            self.servidor.get_channel(canal)._overwrites = [
                discord.abc._Overwrites({"id": 1, "type": 0, "allow": "0", "deny": str(negar.pair()[1].value)})
            ]

    async def test_painel_sai_com_e_sem_banner(self):
        envios = await self.usar("!painel-storeclub")
        self.assertEqual((envios[0][1], envios[0][3]), (LOJA, ["storeclub.png"]))
        for trecho in ("roxy:loja:comprar:0", "roxy:loja:cupom:0", "bolsadedinheiro"):
            self.assertIn(trecho, str(envios[0][2]))
        self.assertNotIn("roxy:loja:produtos", str(envios[0][2]))
        self.salvas.clear()
        with patch.object(storeclub, "BANNER_STORECLUB", storeclub.PASTA_BANNERS / "sumiu.png"):
            envios = await self.usar("!painel-storeclub")
        self.assertEqual((envios[0][1], envios[0][3]), (LOJA, []))
        self.assertIn("git add -A", str(envios[1][2]))

    async def test_painel_sai_mesmo_com_emoji_apagado(self):
        enviar = self._enviar

        async def recusar(canal, *, params):
            if "bolsadedinheiro" in params.multipart[0]["value"]:
                raise discord.HTTPException(Mock(status=400, reason="x"), {"code": 50035, "message": "Invalid Form Body"})
            return await enviar(canal, params=params)

        with patch.object(self.bot.http, "send_message", recusar):
            envios = await self.usar("!painel-storeclub")
        self.assertEqual(envios[0][1], LOJA)
        self.assertIn("🛍️", str(envios[0][2]))

    async def test_pedido_abre_canal_privado_e_chama_a_equipe(self):
        resposta = await self.comprar(cupom=" storeclub5 ")
        self.assertIn(f"<#{NOVO}>", resposta)
        _, _, corpo, anexos = next(envio for envio in self.enviadas if envio[1] == NOVO)
        self.assertEqual(anexos, ["storeclub.png"])
        self.assertIn("`STORECLUB5` (5%)", str(corpo["components"]))
        self.assertCountEqual(corpo["allowed_mentions"]["roles"], [CARGO_VENDEDOR_ID, CARGO_CHEFE_VENDAS_ID])
        regras = {int(o["id"]): o for o in self.criados[0]["permission_overwrites"]}
        ver = discord.Permissions(view_channel=True).value
        self.assertTrue(int(regras[1]["deny"]) & ver)
        for quem in (self.lia.id, CARGO_VENDEDOR_ID, CARGO_CHEFE_VENDAS_ID, self.queiroz.id):
            self.assertTrue(int(regras[quem]["allow"]) & ver)
        self.assertNotIn(CARGO_MOD, regras)
        self.assertTrue(self.cog.e_pedido(NOVO))
        # Um por pessoa, e o cupom não vale em dois pedidos.
        self.assertIn("já tem um pedido", await self.comprar())
        self.assertEqual(len(self.criados), 1)

    async def test_venda_completa(self):
        self.fechar_canais()
        await self.comprar(cupom="STORECLUB5")
        self.assertIn("é da equipe", self.dito(await self.tocar(self.lia, "confirmar", 1)))
        await self.tocar(self.vendedor, "assumir", 1)
        self.assertIn("já está com", self.dito(await self.tocar(self.chefe, "assumir", 1)))
        modal = (await self.tocar(self.chefe, "confirmar", 1)).response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, FormularioConfirmar)
        self.assertIn("Não entendi", await self.vender(1, "vinte"))
        self.enviadas.clear()
        self.assertIn("R$ 19,00", await self.vender(1, "19", self.chefe))
        pedido = await self.loja.pedido(1)
        # Quem assumiu fica com a venda, mesmo que outra pessoa confirme.
        self.assertEqual((pedido.status, pedido.valor, pedido.vendedor_id), (CONCLUIDO, 1900, self.vendedor.id))
        registro, conversa = self.em(VENDAS)
        for trecho in ("Venda #1", "R$ 19,00", "`STORECLUB5`", f"<@{self.vendedor.id}>"):
            self.assertIn(trecho, registro)
        self.assertIn("pedido-1.txt", conversa)
        self.assertFalse(self.cog.e_pedido(NOVO))
        self.assertIn("já foi encerrado", await self.vender(1))
        self.assertIn("já usou", await self.comprar(cupom="STORECLUB5"))

    async def test_conversa_nunca_vai_para_canal_que_o_cliente_ve(self):
        await self.comprar()
        self.enviadas.clear()
        await self.vender(1)
        self.assertEqual(len(self.em(VENDAS)), 1)
        self.assertNotIn(".txt", self.em(VENDAS)[0])
        self.assertIn("pedido-1.txt", self.em(GERENCIA)[0])

    async def test_cancelar_devolve_o_cupom(self):
        await self.comprar(cupom="STORECLUB5")
        self.assertIn("outro pedido seu", await self.loja.problema_do_cupom(1, self.lia.id, "STORECLUB5"))
        self.assertIn("cancelado", self.dito(await self.tocar(self.lia, "cancelar", 1)))
        self.assertEqual(await self.loja.problema_do_cupom(1, self.lia.id, "STORECLUB5"), "")
        # O canal apagado à mão e a saída do servidor também encerram.
        self.servidor._remove_channel(self.servidor.get_channel(NOVO))
        await self.comprar(cupom="STORECLUB5")
        await self.cog.on_guild_channel_delete(self.servidor.get_channel(NOVO + 1))
        await self.comprar(cupom="STORECLUB5")
        await self.cog.on_member_remove(self.lia)
        self.assertEqual([(await self.loja.pedido(n)).status for n in (1, 2, 3)], [CANCELADO] * 3)
        self.assertIn("vários pedidos", await self.comprar())

    async def test_falha_ao_abrir_nao_prende_nada(self):
        with patch.object(self.bot.http, "create_channel", AsyncMock(side_effect=discord.Forbidden(Mock(status=403, reason="x"), "x"))):
            self.assertIn("Gerenciar canais", await self.comprar(cupom="STORECLUB5"))
        envio = patch.object(self.bot.http, "send_message", AsyncMock(side_effect=discord.Forbidden(Mock(status=403, reason="x"), "x")))
        with envio, patch.object(self.bot.http, "delete_channel", AsyncMock()) as apagar:
            self.assertIn("Não consegui abrir", await self.comprar(cupom="STORECLUB5"))
        apagar.assert_awaited_once()
        self.assertEqual(await self.loja.abertos(), [])
        self.assertEqual(await self.loja.problema_do_cupom(1, self.lia.id, "STORECLUB5"), "")

    async def test_so_tres_podem_mexer_nos_cupons(self):
        self.fechar_canais()
        admin = self.membro(60, "Admin", cargos=(2,))
        self.assertTrue(admin.guild_permissions.administrator)
        for quem in (admin, self.mod, self.vendedor, self.lia):
            for acao in ("novocupom", "tiracupom", "divulgar", "novoproduto", "tiraproduto"):
                interacao = await self.tocar(quem, acao)
                interacao.response.send_modal.assert_not_awaited()
                self.assertIn("Esse painel é só", self.dito(interacao))
            # Nem com o formulário já aberto antes de perder o cargo.
            self.assertIn("não pode mais", await self.novo_cupom(quem=quem))
            interacao = self.clique(quem)
            await self.cog.escolheu(interacao, "tiracupom", "STORECLUB5")
            self.assertIn("não pode mais", self.dito(interacao))
            for comando in ("painel-cupons", "vendas", "teste-pedido", "teste-cupom STORECLUB5"):
                self.assertIn("Isso é só com", str((await self.usar(f"!{comando}", quem, canal=VENDAS))[0][2]))
        self.assertEqual([c.codigo for c in await self.loja.cupons(1)], ["STORECLUB5"])
        for quem in (self.dono, self.queiroz, self.chefe):
            interacao = await self.tocar(quem, "novocupom")
            self.assertIsInstance(interacao.response.send_modal.await_args.args[0], FormularioCupom)

    async def test_painel_de_cupons_acompanha_as_mudancas(self):
        self.assertIn("todo mundo veria", str((await self.usar("!painel-cupons"))[0][2]))
        self.fechar_canais()
        envios = await self.usar("!painel-cupons", self.chefe, canal=VENDAS)
        self.assertIn("STORECLUB5", str(envios[0][2]))
        self.enviadas.clear()
        self.assertIn("criado", await self.novo_cupom("verao10", "10%", "1", "7", False))
        edicao, aviso = self.em(VENDAS, "edita")[0], self.em(VENDAS, "envia")[0]
        for trecho in ("`VERAO10`", "0/1 usos", "secreto"):
            self.assertIn(trecho, edicao)
        self.assertIn(f"<@{self.chefe.id}> criou", aviso)
        # O secreto funciona, mas não aparece para os membros.
        self.assertNotIn("VERAO10", self.dito(await self.tocar(self.lia, "cupom")))
        self.assertIn("10% de desconto", await self.comprar(cupom="verao10"))
        self.assertIn("esgotou", await self.comprar(self.mod, cupom="VERAO10"))
        # Removido: some na hora, e o pedido aberto mantém o combinado.
        interacao = self.clique(self.chefe)
        await self.cog.escolheu(interacao, "tiracupom", "VERAO10")
        self.assertIn("Removi", self.dito(interacao))
        self.assertEqual((await self.loja.pedido(1)).desconto, 10)
        self.assertEqual(await self.loja.problema_do_cupom(1, 999, "VERAO10"), "esse código não existe")

    async def test_cupom_removido_nao_volta_sozinho(self):
        await self.loja.remover_cupom(1, "STORECLUB5")
        await self.usar("!painel-storeclub")
        self.assertEqual(await self.loja.cupons(1), [])
        self.assertIn("Nenhum cupom ativo", self.dito(await self.tocar(self.lia, "cupom")))

    async def test_recusa_cupom_invalido(self):
        for dados, trecho in (
            (("VERÃO",), "sem acento"), (("AB",), "sem acento"), (("OK1", "0"), "**1** a **100**"), (("OK1", "101"), "**1** a **100**"),
            (("OK1", "5,5"), "**1** a **100**"), (("OK1", "5", "muitos"), "precisam ser números"), (("OK1", "5", "", "999"), "365"),
        ):
            self.assertIn(trecho, await self.novo_cupom(*dados))
        await self.novo_cupom("VELHO", "5", "", "1")
        async with self.db.sessions() as sessao:
            await sessao.execute(update(LojaCupom).where(LojaCupom.codigo == "VELHO").values(vence_em=int(time.time()) - 1))
            await sessao.commit()
        self.assertIn("já venceu", await self.comprar(cupom="VELHO"))
        self.assertNotIn("VELHO", self.dito(await self.tocar(self.lia, "cupom")))

    async def test_cupom_pode_entrar_depois_de_abrir(self):
        self.assertIn("não existe", await self.comprar(cupom="ERRADO"))
        interacao = self.clique(self.lia)
        await self.cog.aplicar_cupom(interacao, 1, "STORECLUB5")
        self.assertIn("reservado", self.dito(interacao))
        self.assertNotIn("roxy:loja:aplicar", self.em(NOVO, "edita")[-1])
        interacao = self.clique(self.lia)
        await self.cog.aplicar_cupom(interacao, 1, "STORECLUB5")
        self.assertIn("já tem um cupom", self.dito(interacao))

    async def test_ultimo_uso_nao_passa_do_limite(self):
        await self.novo_cupom("UNICO", "50", "1")
        await asyncio.gather(self.comprar(self.lia, cupom="UNICO"), self.comprar(self.mod, cupom="UNICO"))
        self.assertEqual(sorted(p.desconto for p in await self.loja.abertos(1)), [0, 50])

    async def test_produtos_com_preco(self):
        await self.usar("!painel-storeclub")
        self.enviadas.clear()
        interacao = self.clique(self.chefe)
        await self.cog.salvar_produto(interacao, "Cargo  VIP", "R$ 20,00", "Cor à escolha")
        self.assertIn("adicionado", self.dito(interacao))
        self.assertIn("roxy:loja:produtos", self.em(LOJA, "edita")[0])
        modal = (await self.tocar(self.lia, "comprar")).response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, FormularioCompra)
        self.assertIn("Cargo VIP", str(modal.to_components()))
        await self.comprar(escolha="1", detalhes="", cupom="STORECLUB5")
        self.assertIn("~~R$ 20,00~~ **R$ 19,00**", self.em(NOVO)[0])
        modal = (await self.tocar(self.vendedor, "confirmar", 1)).response.send_modal.await_args.args[0]
        self.assertEqual(modal.valor.component.default, "19,00")
        # O preço novo não muda um pedido que já está aberto.
        await self.cog.salvar_produto(self.clique(self.chefe), "cargo vip", "30", "")
        self.assertEqual([p.preco for p in await self.loja.produtos(1)], [3000])
        self.assertEqual((await self.loja.pedido(1)).preco, 2000)
        await self.cog.escolheu(self.clique(self.chefe), "tiraproduto", "1")
        self.assertIn("sair da lista", self.dito(await self._escolher_sumido()))

    async def _escolher_sumido(self):
        interacao = self.clique(self.mod)
        await self.cog.criar_pedido(interacao, escolha="1", detalhes="", cupom="")
        return interacao

    def test_lista_cheia_cabe_na_mensagem(self):
        produtos = [LojaProduto(nome="n" * 80, preco=100_000, descricao="d" * 60) for _ in range(24)]
        self.assertLess(len(lista_de_produtos(produtos)), 3900)

    async def test_ninguem_atende_a_propria_compra(self):
        await self.comprar(self.vendedor)
        for acao in ("assumir", "confirmar"):
            self.assertIn("própria compra", self.dito(await self.tocar(self.vendedor, acao, 1)))

    async def test_avaliacao_e_publicada_uma_vez(self):
        await self.comprar()
        self.assertIn("depois da compra", self.dito(await self.tocar(self.lia, "avaliar", 1)))
        await self.vender(1)
        self.assertIn("Só quem comprou", self.dito(await self.tocar(self.vendedor, "avaliar", 1)))
        self.enviadas.clear()
        for _ in range(2):
            await self.cog.avaliar(self.clique(self.lia), 1, 5, "Amei @everyone **muito**")
        self.assertEqual(len(self.em(AVALIACOES)), 1)
        self.assertIn("⭐⭐⭐⭐⭐", self.em(AVALIACOES)[0])
        self.assertEqual(self.enviadas[0][2]["allowed_mentions"], {"parse": []})

    async def test_divulga_so_quando_pedem(self):
        self.assertEqual(self.em(PROMOCOES), [])
        interacao = self.clique(self.chefe)
        await self.cog.escolheu(interacao, "divulgar", "STORECLUB5")
        self.assertIn("divulgado", self.dito(interacao))
        self.assertIn("`STORECLUB5`", self.em(PROMOCOES)[0])

    async def test_pedido_de_teste_e_real_mas_nao_conta(self):
        self.fechar_canais()
        envios = await self.usar("!teste-pedido STORECLUB5", self.chefe, canal=VENDAS)
        self.assertIn("TESTE", self.em(NOVO)[0])
        self.assertNotIn(f"<@&{CARGO_VENDEDOR_ID}>", self.em(NOVO)[0])
        self.assertIn(f"<#{NOVO}>", str(envios[-1][2]))
        # No teste, a mesma pessoa compra e atende.
        await self.tocar(self.chefe, "assumir", 1)
        self.enviadas.clear()
        await self.vender(1, "19", self.chefe)
        self.assertIn("TESTE", self.em(VENDAS)[0])
        await self.cog.avaliar(self.clique(self.chefe), 1, 5, "")
        self.assertEqual(self.em(AVALIACOES), [])
        self.assertEqual(await self.loja.problema_do_cupom(1, self.chefe.id, "STORECLUB5"), "")
        self.assertEqual((await self.loja.resumo(1, 30)).vendas, 0)

    async def test_comandos_de_teste(self):
        texto = str((await self.usar("!teste-loja"))[0][2])
        self.assertIn("❌ Categoria da loja", texto)
        self.assertIn("✅ **Gerenciar canais**", texto)
        self.assertIn("R$ 95,00", str((await self.usar("!teste-cupom storeclub5"))[0][2]))
        self.assertIn("não existe", str((await self.usar("!teste-cupom NADA"))[0][2]))
        envios = await self.usar("!teste-venda")
        self.assertEqual([canal for _, canal, _, _ in envios], [VENDAS, CHAT])
        self.assertIn("TESTE", str(envios[0][2]))

    async def test_resumo_das_vendas(self):
        self.fechar_canais()
        await self.cog.salvar_produto(self.clique(self.chefe), "VIP", "20", "")
        await self.comprar(escolha="1", cupom="STORECLUB5")
        await self.vender(1, "19")
        await self.cog.avaliar(self.clique(self.lia), 1, 4, "")
        await self.comprar(self.mod)
        texto = str((await self.usar("!vendas", self.chefe, canal=VENDAS))[0][2])
        for trecho in ("**Vendas:** 1", "**Total:** R$ 19,00", "**Descontos dados:** R$ 1,00", "**Abertos agora:** 1", "4,0 de 5", "VIP: 1"):
            self.assertIn(trecho, texto)
        self.assertIn("todo mundo veria", str((await self.usar("!vendas", self.chefe))[0][2]))
        relatorio = str((await self.usar("!relatorio", canal=GERENCIA))[0][2])
        self.assertIn("1 venda(s)", relatorio)
        self.assertNotIn("R$", relatorio)

    async def test_lembra_a_equipe_uma_vez(self):
        await self.comprar()
        async with self.db.sessions() as sessao:
            await sessao.execute(update(LojaPedido).values(criado_em=int(time.time()) - 7 * 3600))
            await sessao.commit()
        self.enviadas.clear()
        for _ in range(2):
            await self.cog.rotina.coro(self.cog)
        self.assertEqual(len(self.em(NOVO)), 1)
        self.assertEqual((await self.loja.pedido(1)).status, ABERTO)
        # Canal apagado com a Roxy desligada: o pedido não fica preso.
        self.servidor._remove_channel(self.servidor.get_channel(NOVO))
        await self.cog.rotina.coro(self.cog)
        self.assertEqual((await self.loja.pedido(1)).status, CANCELADO)
