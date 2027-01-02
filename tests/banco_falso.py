"""Um Efí Bank de mentira, com as mesmas rotas e respostas, e a base dos testes da loja."""

import base64
import json
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import discord
import httpx2 as httpx
from base import CARGO_MOD, COMPROVANTES, GERENCIA, NOVO, VENDAS, ServidorTest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import NoEncryption, pkcs12
from cryptography.x509.oid import NameOID
from sqlalchemy import update

from roxybot.equipe import DONO_ID
from roxybot.loja.efi import ConfigEfi, Efi
from roxybot.loja.equipe import CARGO_CHEFE_VENDAS_ID, CARGO_VENDEDOR_ID
from roxybot.models import LojaPagamento

CHAVE = "123e4567-e12b-12d1-a456-426655440000"


def certificado(dias=365) -> str:
    chave, nome = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "loja")])
    agora = datetime.now(UTC)
    feito = (
        x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
        .serial_number(1).not_valid_before(agora - timedelta(days=1)).not_valid_after(agora + timedelta(days=dias, hours=1))
        .sign(chave, hashes.SHA256())
    )
    return base64.b64encode(pkcs12.serialize_key_and_certificates(b"loja", chave, feito, None, NoEncryption())).decode()


CERTIFICADO = certificado()


def config(**outros) -> ConfigEfi:
    dados = {"client_id": "id-da-loja", "client_secret": "segredo-da-loja", "certificado": CERTIFICADO, "chave": CHAVE}
    return ConfigEfi(**(dados | outros))


class BancoFalso:
    def __init__(self):
        self.cobrancas, self.pedidos, self.fora, self.entradas = {}, [], False, 0
        self.escopos, self.recusar_token = "cob.write cob.read", 0

    def efi(self, **outros) -> Efi:
        return Efi(config(**outros), transporte=httpx.MockTransport(self.responder))

    def responder(self, pedido: httpx.Request) -> httpx.Response:
        caminho = pedido.url.path
        self.pedidos.append((pedido.method, caminho))
        if self.fora:
            raise httpx.ConnectError("sem rede")
        if caminho == "/oauth/token":
            basico = base64.b64decode(pedido.headers["Authorization"].removeprefix("Basic ")).decode()
            if basico != "id-da-loja:segredo-da-loja":
                return httpx.Response(401, json={"error": "invalid_client", "eco": basico})
            self.entradas += 1
            return httpx.Response(200, json={"access_token": f"t{self.entradas}", "expires_in": 3600, "scope": self.escopos})
        if pedido.headers["Authorization"] != f"Bearer t{self.entradas}" or self.recusar_token:
            self.recusar_token = max(self.recusar_token - 1, 0)
            return httpx.Response(401, json={"error": "token"})
        txid = caminho.rsplit("/", 1)[-1]
        if pedido.method == "PUT":
            corpo = json.loads(pedido.content)
            self.cobrancas[txid] = corpo | {
                "txid": txid, "status": "ATIVA", "revisao": 0, "pixCopiaECola": f"00020101021226830014BR.GOV.BCB.PIX2561exemplo/{txid}6304ABCD",
            }
            return httpx.Response(201, json=self.cobrancas[txid])
        if txid not in self.cobrancas:
            return httpx.Response(404, json={"nome": "cobranca_nao_encontrada", "mensagem": "x"})
        cobranca = self.cobrancas[txid]
        if pedido.method == "PATCH":
            if cobranca["status"] != "ATIVA":
                return httpx.Response(400, json={"nome": "cobranca_invalida", "mensagem": "não está ativa"})
            cobranca["status"] = json.loads(pedido.content)["status"]
        return httpx.Response(200, json=cobranca)

    def pagar(self, txid=None, valor=None, e2e=None):
        txid = txid or list(self.cobrancas)[-1]
        cobranca = self.cobrancas[txid]
        assert cobranca["status"] == "ATIVA", "o banco recusa quem paga uma cobrança que não está ativa"
        pagador = {"cpf": "52998224725", "nome": "Fulana Pagadora"}
        cobranca["status"] = "CONCLUIDA"
        cobranca["pix"] = [
            {"endToEndId": e2e or f"E{txid}", "txid": txid, "valor": valor or cobranca["valor"]["original"], "horario": "x", "pagador": pagador}
        ]

    def devolver(self, txid, valor):
        pix = self.cobrancas[txid]["pix"][0]
        pix.setdefault("devolucoes", []).append({"id": "d", "valor": valor, "status": "DEVOLVIDO"})


class LojaBase(ServidorTest):
    """Servidor com equipe de vendas, cliente e o banco de mentira ligado."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.cog, self.gestao = self.bot.get_cog("Storeclub"), self.bot.get_cog("StoreclubGestao")
        self.loja, self.caixa = self.cog.loja, self.cog.caixa
        self.banco = BancoFalso()
        self.caixa.efi, self.caixa.problema = self.banco.efi(), ""
        # Por padrão, os canais são abertos a todos.
        self.servidor.default_role._permissions = discord.Permissions(view_channel=True).value
        self.queiroz = self.membro(DONO_ID, "Queiroz")
        self.chefe = self.membro(50, "Bel", cargos=(CARGO_CHEFE_VENDAS_ID,))
        self.vendedor = self.membro(51, "Téo", cargos=(CARGO_VENDEDOR_ID,))
        self.mod = self.membro(52, "Mod", cargos=(CARGO_MOD,))
        self.lia = self.membro(77, "Lia")
        await self.loja.criar_primeiro_cupom(1, "STORECLUB5", 5)
        self.bot.http.delete_message = AsyncMock()

    async def comprar(self, quem=None, escolha="outro", detalhes="Cargo roxo", cupom="", aceitou=True):
        interacao = self.clique(quem or self.lia)
        await self.cog.criar_pedido(interacao, escolha=escolha, detalhes=detalhes, cupom=cupom, aceitou=aceitou)
        return self.dito(interacao)

    async def tocar(self, quem, acao, id_=0):
        interacao = self.clique(quem)
        await self.cog.apertou(interacao, acao, id_)
        return interacao

    async def cobrar(self, id_=1, valor="20", quem=None):
        interacao = self.clique(quem or self.vendedor)
        await self.cog.gerar_pix(interacao, id_, valor)
        return self.dito(interacao)

    async def conferir(self):
        """Uma volta da conferência automática."""
        self.cog._proxima.clear()
        await self.cog.conferir_pix.coro(self.cog)

    async def vender(self, id_=1, valor="20"):
        """O caminho inteiro: cobra, o cliente paga, o banco confirma e o vendedor entrega."""
        await self.cobrar(id_, valor)
        self.banco.pagar()
        await self.conferir()
        await self.tocar(self.vendedor, "entregar", id_)

    async def novo_cupom(self, codigo="VERAO10", desconto="10", limite="", dias="", publico=True, quem=None):
        interacao = self.clique(quem or self.chefe)
        await self.gestao.salvar_cupom(interacao, codigo, desconto, limite, dias, publico)
        return self.dito(interacao)

    async def status(self, id_=1):
        return (await self.loja.pedido(id_)).status

    async def envelhecer(self, segundos):
        """Como se as cobranças tivessem sido criadas há mais tempo."""
        async with self.db.sessions() as sessao:
            await sessao.execute(
                update(LojaPagamento).values(vence_em=LojaPagamento.vence_em - segundos, criado_em=int(time.time()) - segundos)
            )
            await sessao.commit()

    def fechar_canais(self):
        """Como no servidor de verdade: os membros não veem os canais internos."""
        for canal in (VENDAS, GERENCIA, COMPROVANTES):
            negar = discord.PermissionOverwrite(view_channel=False)
            self.servidor.get_channel(canal)._overwrites = [
                discord.abc._Overwrites({"id": 1, "type": 0, "allow": "0", "deny": str(negar.pair()[1].value)})
            ]

    def mensagem_em(self, autor, texto, canal=NOVO):
        mensagem = discord.Message(
            state=self.bot._connection, channel=self.servidor.get_channel(canal), data=self._mensagem(canal, texto, autor)
        )
        mensagem.author = autor
        return mensagem
