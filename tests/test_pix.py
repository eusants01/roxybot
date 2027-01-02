"""O caminho do dinheiro. Cada teste é uma forma de perder uma venda, cobrar errado ou ser enganado."""

import asyncio
import base64
import ssl
import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
from banco_falso import CERTIFICADO, CHAVE, BancoFalso, LojaBase, certificado, config
from base import AVALIACOES, COMPROVANTES, GERENCIA, NOVO, VENDAS
from sqlalchemy import update

from roxybot.cogs import storeclub
from roxybot.loja import caixa
from roxybot.loja.banco import ABERTO, CANCELADO, CONCLUIDO, DEVOLVIDO, PAGO
from roxybot.loja.cartoes import FormularioValor
from roxybot.loja.efi import Efi, EfiErro, _contexto, abrir_certificado
from roxybot.loja.equipe import CARGO_CHEFE_VENDAS_ID, CARGO_VENDEDOR_ID
from roxybot.models import LojaPagamento, LojaPedido


class EfiTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.banco = BancoFalso()
        self.efi = self.banco.efi()
        self.addAsyncCleanup(self.efi.fechar)

    async def test_cria_consulta_e_cancela(self):
        txid = "a" * 32
        cobranca = await self.efi.criar(txid, 1900, 1800, "Pedido 1")
        self.assertEqual((cobranca.valor, cobranca.chave, cobranca.paga), (1900, CHAVE, False))
        self.assertEqual(self.banco.cobrancas[txid]["valor"]["original"], "19.00")
        self.assertNotIn("devedor", self.banco.cobrancas[txid])
        self.assertIsNone(await self.efi.consultar("b" * 32))
        self.assertEqual((await self.efi.cancelar(txid)).status, "REMOVIDA_PELO_USUARIO_RECEBEDOR")
        # Uma entrada só para todos os pedidos.
        self.assertEqual(self.banco.entradas, 1)

    async def test_entra_de_novo_quando_o_acesso_vence(self):
        await self.efi.criar("a" * 32, 100, 60, "x")
        self.banco.recusar_token = 1
        self.assertIsNotNone(await self.efi.consultar("a" * 32))
        self.assertEqual(self.banco.entradas, 2)

    async def test_erros_nao_contam_segredos(self):
        with self.assertRaises(EfiErro) as erro:
            await self.banco.efi(client_secret="senha-errada").conectar()
        self.assertNotIn("senha-errada", str(erro.exception))
        self.assertNotIn("segredo", repr(config()) + repr(self.efi.config))
        self.assertNotIn(CERTIFICADO[:20], repr(config()))
        self.banco.fora = True
        with self.assertRaisesRegex(EfiErro, "ConnectError"):
            await self.efi.consultar("a" * 32)

    def test_certificado(self):
        pem, vence = abrir_certificado(CERTIFICADO)
        self.assertIn(b"PRIVATE KEY", pem)
        self.assertGreater(vence.timestamp(), time.time() + 360 * 86_400)
        self.assertIsInstance(_contexto(pem), ssl.SSLContext)
        # Também aceita o PEM, puro, em base64 ou com as quebras trocadas.
        for texto in (pem.decode(), base64.b64encode(pem).decode(), pem.decode().replace("\n", "\\n")):
            self.assertIsInstance(_contexto(abrir_certificado(texto)[0]), ssl.SSLContext)
        for ruim in ("isto não é base64!", base64.b64encode(b"qualquer coisa").decode(), CERTIFICADO[:400]):
            with self.assertRaises(EfiErro):
                abrir_certificado(ruim)
        so_certificado = pem[pem.index(b"-----BEGIN CERTIFICATE"):]
        with self.assertRaises(EfiErro):
            _contexto(so_certificado)

    def test_configuracao_incompleta(self):
        with self.assertRaisesRegex(EfiErro, "EFI_CHAVE_PIX"):
            Efi(config(chave=""))
        with self.assertRaisesRegex(EfiErro, "EFI_AMBIENTE"):
            Efi(config(ambiente="teste"))


class PixTest(LojaBase):
    async def test_venda_completa(self):
        self.fechar_canais()
        await self.comprar(cupom="STORECLUB5")
        self.assertIn("é da equipe", self.dito(await self.tocar(self.lia, "pix", 1)))
        await self.tocar(self.vendedor, "assumir", 1)
        modal = (await self.tocar(self.vendedor, "pix", 1)).response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, FormularioValor)
        self.enviadas.clear()
        self.assertIn("R$ 19,00", await self.cobrar(1, "19"))
        _, _, corpo, anexos = next(envio for envio in self.enviadas if envio[1] == NOVO and envio[0] == "envia")
        pagamento = await self.caixa.atual(1)
        self.assertEqual(anexos, ["pix-1.png"])
        self.assertIn(pagamento.codigo, str(corpo["components"]))
        self.assertIn(pagamento.codigo, self.dito(await self.tocar(self.lia, "copiar", 1)))

        # Enquanto o banco não confirma, nada anda, nem na mão.
        await self.conferir()
        self.assertEqual(await self.status(), ABERTO)
        for quem in (self.dono, self.chefe, self.vendedor):
            self.assertIn("depois que o banco confirmar", self.dito(await self.tocar(quem, "entregar", 1)))
        self.assertIn("Pix já foi gerado", self.dito(await self.tocar(self.lia, "aplicar", 1)))

        self.enviadas.clear()
        self.banco.pagar()
        await self.conferir()
        pedido = await self.loja.pedido(1)
        self.assertEqual((pedido.status, pedido.valor, pedido.vendedor_id), (PAGO, 1900, self.vendedor.id))
        registro, = self.em(VENDAS)
        for trecho in ("Venda #1", "R$ 19,00", "`STORECLUB5`", f"<@{self.vendedor.id}>", f"E{pagamento.txid}"):
            self.assertIn(trecho, registro)
        aviso = self.em(NOVO, "envia")[0]
        self.assertIn("o banco confirmou **R$ 19,00**", aviso)
        self.assertIn("roxy:loja:entregar:1", aviso)
        # O QR Code some da tela, e nada do pagador é guardado.
        self.assertIn("**Pago.**", "".join(self.em(NOVO, "edita")))
        self.assertNotIn("Fulana", str(self.enviadas))
        self.assertNotIn("52998224725", str(self.enviadas))
        # Conferir de novo não repete nada.
        self.enviadas.clear()
        await self.conferir()
        self.assertEqual(self.enviadas, [])

        self.assertIn("já foi pago", self.dito(await self.tocar(self.lia, "cancelar", 1)))
        self.assertIn("é da equipe", self.dito(await self.tocar(self.lia, "entregar", 1)))
        self.assertIn("registrada", self.dito(await self.tocar(self.vendedor, "entregar", 1)))
        self.assertEqual(await self.status(), CONCLUIDO)
        self.assertIn("pedido-1.txt", self.em(VENDAS)[0])
        self.assertFalse(self.cog.e_pedido(NOVO))
        self.assertIn("já usou", await self.comprar(cupom="STORECLUB5"))

    async def test_valor_ou_chave_diferente_nao_confirma(self):
        for campo, valor in (("valor", {"original": "0.01"}), ("chave", "outra-chave")):
            with self.subTest(campo):
                await self.comprar(self.lia if campo == "valor" else self.mod)
                id_ = 1 if campo == "valor" else 2
                await self.cobrar(id_)
                self.banco.pagar()
                list(self.banco.cobrancas.values())[-1][campo] = valor
                self.enviadas.clear()
                await self.conferir()
                self.assertEqual(await self.status(id_), ABERTO)
                self.assertIn("não batem", self.em(GERENCIA)[0])
                self.assertEqual(self.em(VENDAS), [])

    async def test_pix_menor_que_a_cobranca_nao_confirma(self):
        await self.comprar()
        await self.cobrar()
        self.banco.pagar(valor="1.00")
        await self.conferir()
        self.assertEqual(await self.status(), ABERTO)
        self.assertIn("não batem", self.em(GERENCIA)[0])

    async def test_o_mesmo_pix_nao_paga_dois_pedidos(self):
        await self.comprar(self.lia)
        await self.cobrar(1)
        self.banco.pagar(e2e="E1")
        await self.conferir()
        await self.comprar(self.mod)
        await self.cobrar(2)
        self.banco.pagar(e2e="E1")
        await self.conferir()
        self.assertEqual([await self.status(1), await self.status(2)], [PAGO, ABERTO])
        self.assertIn("não batem", self.em(GERENCIA)[0])

    async def test_dois_bots_no_ar_anunciam_uma_vez(self):
        await self.comprar()
        await self.cobrar()
        self.banco.pagar()
        pagamento = await self.caixa.atual(1)
        outra = caixa.Caixa(self.db, self.banco.efi())
        achados = await asyncio.gather(self.caixa.conferir(pagamento), outra.conferir(pagamento))
        self.assertEqual(sorted(a.name for a in achados), ["NADA", "PAGOU"])

    async def test_trocar_o_pix_derruba_o_anterior_no_banco(self):
        await self.comprar()
        await self.cobrar(1, "20")
        antigo = await self.caixa.atual(1)
        self.enviadas.clear()
        await self.cobrar(1, "15")
        self.assertTrue(self.banco.cobrancas[antigo.txid]["status"].startswith("REMOVIDA"))
        self.assertIn("foi trocado", "".join(self.em(NOVO, "edita")))
        self.banco.pagar()
        await self.conferir()
        self.assertEqual((await self.loja.pedido(1)).valor, 1500)

    async def test_pix_vence_e_o_cliente_renova(self):
        await self.comprar()
        await self.cobrar()
        self.assertIn("ainda vale", self.dito(await self.tocar(self.lia, "renovar", 1)))
        await self.envelhecer(caixa.VALIDADE + caixa.FOLGA + 5)
        self.enviadas.clear()
        await self.conferir()
        self.assertIn("roxy:loja:renovar:1", self.em(NOVO, "edita")[0])
        self.assertTrue(list(self.banco.cobrancas.values())[0]["status"].startswith("REMOVIDA"))
        self.assertIn("não vale mais", self.dito(await self.tocar(self.lia, "copiar", 1)))
        self.assertIn("R$ 20,00", self.dito(await self.tocar(self.lia, "renovar", 1)))
        self.banco.pagar()
        await self.conferir()
        self.assertEqual(await self.status(), PAGO)

    async def test_cancelar_derruba_a_cobranca(self):
        await self.comprar()
        await self.cobrar()
        self.assertIn("Pedido cancelado", self.dito(await self.tocar(self.lia, "cancelar", 1)))
        self.assertTrue(list(self.banco.cobrancas.values())[0]["status"].startswith("REMOVIDA"))
        self.assertIn("Não pague por ele", "".join(self.em(NOVO, "edita")))
        self.assertEqual(await self.status(), CANCELADO)

    async def test_pagou_no_instante_em_que_cancelaram(self):
        await self.comprar()
        await self.cobrar()
        self.banco.pagar()
        self.assertIn("caiu antes do cancelamento", self.dito(await self.tocar(self.lia, "cancelar", 1)))
        self.assertEqual(await self.status(), PAGO)

    async def test_pagou_um_pedido_que_ja_nao_existia(self):
        """O banco estava fora do ar no cancelamento, e a pessoa pagou antes de a cobrança cair."""
        await self.comprar()
        await self.cobrar()
        self.banco.fora = True
        await self.tocar(self.lia, "cancelar", 1)
        self.assertEqual(await self.status(), CANCELADO)
        self.banco.fora = False
        self.banco.pagar()
        self.enviadas.clear()
        await self.conferir()
        self.assertIn("precisa devolver", self.em(GERENCIA)[0])
        self.assertEqual((await self.status(), self.em(VENDAS)), (CANCELADO, []))
        self.enviadas.clear()
        await self.conferir()
        await self.cog.rotina.coro(self.cog)
        self.assertEqual(self.em(GERENCIA), [])

    async def test_cobranca_de_pedido_cancelado_cai_quando_o_banco_volta(self):
        await self.comprar()
        await self.cobrar()
        self.banco.fora = True
        await self.tocar(self.lia, "cancelar", 1)
        self.banco.fora = False
        await self.conferir()
        self.assertTrue(list(self.banco.cobrancas.values())[0]["status"].startswith("REMOVIDA"))
        self.assertEqual(await self.caixa.vivas(), [])

    async def test_banco_fora_do_ar(self):
        await self.comprar()
        self.banco.fora = True
        self.assertIn("não criou o Pix", await self.cobrar())
        self.banco.fora = False
        await self.cobrar()
        self.banco.pagar()
        self.banco.fora = True
        self.enviadas.clear()
        for _ in range(storeclub.FALHAS_PARA_AVISAR + 3):
            await self.conferir()
        # Avisa uma vez, não confirma nada e não perde o pagamento.
        self.assertEqual(len(self.em(GERENCIA)), 1)
        self.assertIn("Não entreguem por comprovante", self.em(GERENCIA)[0])
        self.assertEqual(await self.status(), ABERTO)
        self.banco.fora = False
        await self.conferir()
        self.assertEqual(await self.status(), PAGO)

    async def test_caiu_entre_o_pagamento_e_o_pedido(self):
        """A Roxy gravou o pagamento e foi reiniciada antes de atualizar o pedido."""
        await self.comprar()
        await self.cobrar()
        self.banco.pagar()
        await self.caixa.conferir(await self.caixa.atual(1))
        self.assertEqual(await self.status(), ABERTO)
        await self.cog.rotina.coro(self.cog)
        self.assertEqual(await self.status(), PAGO)

    async def test_caiu_no_meio_da_criacao(self):
        await self.comprar()
        await self.cobrar()
        async with self.db.sessions() as sessao:
            await sessao.execute(update(LojaPagamento).values(estado=caixa.CRIANDO, codigo=""))
            await sessao.commit()
        await self.envelhecer(caixa.FOLGA + 5)
        await self.conferir()
        self.assertEqual(await self.caixa.vivas(), [])
        self.assertTrue(list(self.banco.cobrancas.values())[0]["status"].startswith("REMOVIDA"))

    async def test_discord_recusa_o_qr_code(self):
        await self.comprar()
        with patch.object(self.bot.http, "send_message", AsyncMock(side_effect=discord.Forbidden(Mock(status=403, reason="x"), "x"))):
            self.assertIn("Não consegui enviar", await self.cobrar())
        self.assertEqual(await self.caixa.vivas(), [])

    async def test_modo_de_testes_do_banco_nunca_vende(self):
        self.caixa.efi = self.banco.efi(ambiente="homologacao")
        await self.comprar()
        self.assertIn("modo de testes", self.dito(await self.tocar(self.vendedor, "pix", 1)))
        # Nem com o formulário já aberto.
        self.assertIn("modo de testes", await self.cobrar())
        self.assertEqual(self.banco.cobrancas, {})

    async def test_sem_credenciais_a_loja_nao_cobra(self):
        self.caixa.efi, self.caixa.problema = None, "Faltam no Railway: `EFI_CLIENT_ID`"
        await self.comprar()
        self.assertIn("não está ligado", self.dito(await self.tocar(self.vendedor, "pix", 1)))
        self.assertIn("EFI_CLIENT_ID", str((await self.usar("!teste-pix"))[0][2]))
        self.assertIn("cancelado", self.dito(await self.tocar(self.lia, "cancelar", 1)))

    async def test_vendedor_nao_da_desconto_por_conta(self):
        await self.gestao.salvar_produto(self.clique(self.chefe), "VIP", "100", "")
        booster = self.membro(90, "Bia", cargos=())
        await self.comprar(booster, escolha="1", cupom="STORECLUB5")
        self.assertIn("R$ 95,00", await self.cobrar(1, "1"))
        with patch.object(storeclub, "percentual_de", return_value=25):
            self.assertIn("R$ 71,25", await self.cobrar(1, "70"))
        self.assertEqual(self.banco.cobrancas, {})
        self.assertIn("limite por pedido", await self.cobrar(1, "1000,01", self.chefe))
        self.assertIn("enviado", await self.cobrar(1, "50", self.chefe))
        self.banco.pagar()
        self.enviadas.clear()
        await self.conferir()
        # A chefia pode, e fica registrado.
        self.assertIn("**Preço de tabela:** R$ 100,00", self.em(VENDAS)[0])
        self.assertIn(f"gerado por:** <@{self.chefe.id}>", self.em(VENDAS)[0])

    async def test_de_graca_so_com_a_chefia(self):
        await self.comprar()
        self.assertIn(f"<@&{CARGO_CHEFE_VENDAS_ID}>", await self.cobrar(1, "0"))
        self.assertEqual(await self.status(), ABERTO)
        self.assertIn("sem cobrança", await self.cobrar(1, "0", self.chefe))
        self.assertEqual((await self.status(), (await self.loja.pedido(1)).valor), (PAGO, 0))
        self.assertEqual(self.banco.cobrancas, {})

    async def test_quem_perdeu_o_cargo_nao_cobra(self):
        await self.comprar()
        self.assertIn("é da equipe", await self.cobrar(1, "20", self.mod))

    async def test_ninguem_atende_nem_entrega_a_propria_compra(self):
        await self.comprar(self.vendedor)
        for acao in ("assumir", "pix"):
            self.assertIn("própria compra", self.dito(await self.tocar(self.vendedor, acao, 1)))
        await self.cobrar(1, "20", self.chefe)
        self.banco.pagar()
        await self.conferir()
        self.assertIn("própria compra", self.dito(await self.tocar(self.vendedor, "entregar", 1)))

    async def test_botao_antigo_de_confirmar_nao_confirma(self):
        await self.comprar()
        modal = (await self.tocar(self.chefe, "confirmar", 1)).response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, FormularioValor)
        self.assertEqual(await self.status(), ABERTO)

    async def test_cobranca_por_fora_e_barrada(self):
        await self.comprar()
        falsos = (
            (self.vendedor, "paga aqui 00020126580014br.gov.bcb.pix0136abc", True, True),
            (self.vendedor, "meu pix é teo@exemplo.com", False, True),
            (self.vendedor, "manda no (11) 98765-4321", False, True),
            (self.lia, "00020126580014BR.GOV.BCB.PIX0136abc", True, False),
        )
        for autor, texto, apaga, alerta in falsos:
            with self.subTest(texto):
                self.enviadas.clear()
                self.bot.http.delete_message.reset_mock()
                await self.cog.on_message(self.mensagem_em(autor, texto))
                self.assertIn("pague **só** pelo Pix que eu gerar", self.em(NOVO)[0])
                self.assertEqual(self.bot.http.delete_message.await_count, int(apaga))
                self.assertEqual(len(self.em(GERENCIA)), int(alerta))
        self.enviadas.clear()
        await self.cobrar()
        codigo = (await self.caixa.atual(1)).codigo
        self.enviadas.clear()
        for autor, texto in ((self.vendedor, "Oi, Lia! Fica R$ 20,00."), (self.lia, "minha chave é lia@exemplo.com"), (self.vendedor, codigo)):
            await self.cog.on_message(self.mensagem_em(autor, texto))
        self.assertEqual(self.enviadas, [])
        # Mandar um "oi" e trocar pela chave depois dá no mesmo.
        antes, depois = (self.mensagem_em(self.vendedor, texto) for texto in ("oi", "meu pix é teo@exemplo.com"))
        await self.cog.on_message_edit(depois, depois)
        self.assertEqual(self.enviadas, [])
        await self.cog.on_message_edit(antes, depois)
        self.assertEqual(len(self.em(GERENCIA)), 1)

    async def test_comprovante_de_cada_venda(self):
        self.fechar_canais()
        await self.gestao.salvar_produto(self.clique(self.chefe), "VIP", "20", "")
        await self.comprar(escolha="1", detalhes="Roxo", cupom="STORECLUB5")
        await self.cobrar(1, "19")
        await self.conferir()
        self.assertEqual(self.em(COMPROVANTES), [])
        self.banco.pagar()
        await self.conferir()
        comprovante, = self.em(COMPROVANTES, "envia")
        pagamento = await self.caixa.atual(1)
        for trecho in (
            "Pedido #1", "falta entregar", f"<@{self.lia.id}> (`{self.lia.id}`)", "VIP", "Roxo", f"<@{self.vendedor.id}>",
            "**Preço de tabela:** R$ 20,00", "`STORECLUB5` (5%)", "**Valor pago:** R$ 19,00", pagamento.e2e, pagamento.txid, "**Termos:**",
        ):
            self.assertIn(trecho, comprovante)
        self.assertNotIn("Fulana", comprovante)
        # Entrega e devolução atualizam o mesmo comprovante.
        await self.tocar(self.vendedor, "entregar", 1)
        self.assertIn("📦 Entregue", self.em(COMPROVANTES, "edita")[-1])
        self.banco.devolver(pagamento.txid, "19.00")
        await self.cog._procurar_devolucoes()
        self.assertIn("**Devolvido:** R$ 19,00", self.em(COMPROVANTES, "edita")[-1])
        self.assertEqual(len(self.em(COMPROVANTES, "envia")), 1)
        self.assertIn("enviado em", str((await self.usar("!comprovante 1", self.chefe))[-1][2]))
        self.assertIn("Não encontrei", str((await self.usar("!comprovante 9", self.chefe))[-1][2]))
        self.assertIn("Isso é só com", str((await self.usar("!comprovante 1", self.vendedor))[-1][2]))

    async def test_comprovante_em_canal_aberto_sai_resumido(self):
        await self.comprar()
        await self.vender()
        texto = "".join(self.em(COMPROVANTES))
        self.assertIn("**Valor pago:** R$ 20,00", texto)
        pagamento = await self.caixa.atual(1)
        for trecho in (pagamento.e2e, pagamento.txid, f"(`{self.lia.id}`)"):
            self.assertNotIn(trecho, texto)

    async def test_comprovante_que_falha_nao_segura_a_venda(self):
        await self.comprar()
        await self.cobrar()
        self.banco.pagar()
        enviar = self._enviar

        async def recusar(canal, *, params):
            if canal == COMPROVANTES:
                raise discord.Forbidden(Mock(status=403, reason="x"), "x")
            return await enviar(canal, params=params)

        with patch.object(self.bot.http, "send_message", recusar):
            await self.conferir()
        self.assertEqual(await self.status(), PAGO)
        self.assertIn("`!comprovante 1`", self.em(GERENCIA)[0])
        self.assertIn("roxy:loja:entregar:1", "".join(self.em(NOVO)))

    async def test_devolucao_sai_da_conta(self):
        self.fechar_canais()
        await self.comprar()
        await self.vender(1, "20")
        txid = (await self.caixa.atual(1)).txid
        self.banco.devolver(txid, "5.00")
        self.enviadas.clear()
        await self.cog._procurar_devolucoes()
        self.assertIn("R$ 5,00 devolvidos", self.em(VENDAS)[0])
        self.assertEqual((await self.loja.resumo(1, 30)).total, 1500)
        self.banco.devolver(txid, "15.00")
        for _ in range(2):
            await self.cog._procurar_devolucoes()
        self.assertEqual(len(self.em(VENDAS)), 2)
        resumo = await self.loja.resumo(1, 30)
        self.assertEqual((await self.status(), resumo.total, resumo.devolvidos, resumo.vendas), (DEVOLVIDO, 0, 1, 0))

    async def test_pago_sem_entrega_nao_fica_esquecido(self):
        await self.comprar()
        await self.cobrar()
        self.banco.pagar()
        await self.conferir()
        async with self.db.sessions() as sessao:
            await sessao.execute(update(LojaPedido).values(criado_em=1, encerrado_em=int(time.time()) - 7 * 3600))
            await sessao.commit()
        self.enviadas.clear()
        for _ in range(2):
            await self.cog.rotina.coro(self.cog)
        self.assertEqual(len(self.em(NOVO)), 1)
        self.assertIn("ainda não foi entregue", self.em(NOVO)[0])
        # Nem se a pessoa sair ou apagarem o canal.
        await self.cog.on_member_remove(self.lia)
        self.assertIn("pago e não entregue", self.em(GERENCIA)[0])
        canal = self.servidor.get_channel(NOVO)
        self.servidor._remove_channel(canal)
        await self.cog.on_guild_channel_delete(canal)
        self.assertIn("antes da entrega", self.em(GERENCIA)[1])

    async def test_conversa_nunca_vai_para_canal_que_o_cliente_ve(self):
        await self.comprar()
        await self.vender()
        self.assertNotIn(".txt", "".join(self.em(VENDAS)))
        self.assertIn("pedido-1.txt", "".join(self.em(GERENCIA)))

    async def test_avaliacao_e_publicada_uma_vez(self):
        await self.comprar()
        self.assertIn("depois da entrega", self.dito(await self.tocar(self.lia, "avaliar", 1)))
        await self.vender()
        self.assertIn("Só quem comprou", self.dito(await self.tocar(self.vendedor, "avaliar", 1)))
        self.enviadas.clear()
        for _ in range(2):
            await self.cog.avaliar(self.clique(self.lia), 1, 5, "Amei @everyone **muito**")
        self.assertEqual(len(self.em(AVALIACOES)), 1)
        self.assertEqual(self.enviadas[0][2]["allowed_mentions"], {"parse": []})

    async def test_apagar_o_canal_guarda_a_conversa_final(self):
        await self.comprar()
        await self.vender()
        self.enviadas.clear()
        with patch.object(self.bot.http, "delete_channel", AsyncMock()) as apagar:
            await self.tocar(self.vendedor, "apagar", 1)
        apagar.assert_awaited_once()
        self.assertIn("pedido-1.txt", self.em(GERENCIA)[0])

    async def test_pedido_de_teste_e_real_mas_nao_conta(self):
        self.fechar_canais()
        envios = await self.usar("!teste-pedido STORECLUB5", self.chefe, canal=VENDAS)
        self.assertIn("**de verdade**", str(envios[-1][2]))
        self.assertIn("TESTE", self.em(NOVO)[0])
        self.assertNotIn(f"<@&{CARGO_VENDEDOR_ID}>", self.em(NOVO)[0])
        # No teste, a mesma pessoa compra e atende.
        await self.cobrar(1, "0,95", self.chefe)
        self.banco.pagar()
        self.enviadas.clear()
        await self.conferir()
        self.assertIn("TESTE", self.em(VENDAS)[0])
        await self.tocar(self.chefe, "entregar", 1)
        await self.cog.avaliar(self.clique(self.chefe), 1, 5, "")
        self.assertEqual(self.em(AVALIACOES), [])
        self.assertEqual(await self.loja.problema_do_cupom(1, self.chefe.id, "STORECLUB5"), "")
        self.assertEqual((await self.loja.resumo(1, 30)).vendas, 0)

    async def test_resumo_das_vendas(self):
        self.fechar_canais()
        await self.gestao.salvar_produto(self.clique(self.chefe), "VIP", "20", "")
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

    async def test_consulta_de_um_pedido(self):
        self.fechar_canais()
        await self.comprar()
        await self.vender()
        texto = str((await self.usar("!pedido 1", self.chefe, canal=VENDAS))[0][2])
        for trecho in ("pago e entregue", (await self.caixa.atual(1)).e2e, "**Termos:** versão"):
            self.assertIn(trecho, texto)
        self.assertIn("todo mundo veria", str((await self.usar("!pedido 1", self.chefe))[0][2]))
        self.assertIn("Isso é só com", str((await self.usar("!pedido 1", self.vendedor, canal=VENDAS))[0][2]))
        self.assertIn("Não encontrei", str((await self.usar("!pedido 99", canal=VENDAS))[0][2]))

    async def test_teste_do_pix(self):
        texto = str((await self.usar("!teste-pix"))[0][2])
        self.assertIn("consultei e encerrei", texto)
        self.assertNotIn("não usa", texto)
        self.assertTrue(list(self.banco.cobrancas.values())[0]["status"].startswith("REMOVIDA"))
        self.banco.escopos = "cob.write cob.read pix.send"
        self.assertIn("`pix.send`", str((await self.usar("!teste-pix"))[0][2]))
        self.banco.escopos = "cob.read"
        self.assertIn("Faltam permissões", str((await self.usar("!teste-pix"))[0][2]))
        self.caixa.efi = self.banco.efi(certificado=certificado(dias=10))
        self.assertIn("❌ Certificado", str((await self.usar("!teste-loja"))[0][2]))
