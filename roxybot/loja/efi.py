"""Conversa com a API Pix do Efí Bank: cria, consulta e cancela cobranças.

Aqui não existe função que envie dinheiro, e a chave de acesso também não deve ter essa permissão.
Os dados de quem paga (nome e CPF) vêm na resposta do banco e são ignorados: nada disso é guardado nem vai para o log.
"""

import asyncio
import base64
import logging
import os
import ssl
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx2 as httpx
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, pkcs12

from .dinheiro import de_api, para_api

log = logging.getLogger(__name__)

ENDERECOS = {"producao": "https://pix.api.efipay.com.br", "homologacao": "https://pix-h.api.efipay.com.br"}
# O mínimo para vender. Qualquer outra permissão só aumenta o estrago se a chave vazar.
PERMISSOES = frozenset({"cob.write", "cob.read"})
ATIVA, CONCLUIDA, REMOVIDA = "ATIVA", "CONCLUIDA", "REMOVIDA_PELO_USUARIO_RECEBEDOR"


class EfiErro(Exception):
    """Falha ao falar com o banco. A mensagem nunca traz credenciais nem dados de quem paga."""


@dataclass(frozen=True, slots=True)
class ConfigEfi:
    client_id: str = field(default="", repr=False)
    client_secret: str = field(default="", repr=False)
    certificado: str = field(default="", repr=False)
    chave: str = field(default="", repr=False)
    ambiente: str = "producao"

    @property
    def faltando(self) -> list[str]:
        nomes = {
            "EFI_CLIENT_ID": self.client_id, "EFI_CLIENT_SECRET": self.client_secret,
            "EFI_CERTIFICADO": self.certificado, "EFI_CHAVE_PIX": self.chave,
        }
        return [nome for nome, valor in nomes.items() if not valor]


@dataclass(frozen=True, slots=True)
class Cobranca:
    txid: str
    status: str
    valor: int
    chave: str
    codigo: str = ""
    # Soma do que entrou e do que já foi devolvido, em centavos.
    recebido: int = 0
    devolvido: int = 0
    e2e: str = ""

    @property
    def paga(self) -> bool:
        return self.status == CONCLUIDA


def abrir_certificado(texto: str) -> tuple[bytes, datetime]:
    """O certificado em PEM e o dia em que vence. Aceita o .p12 em base64 ou o PEM."""
    if "-----BEGIN" in texto:
        # Algumas telas trocam a quebra de linha por \\n.
        pem = texto.replace("\\n", "\n").encode()
    else:
        try:
            dados = base64.b64decode("".join(texto.split()), validate=True)
        except ValueError:
            raise EfiErro("EFI_CERTIFICADO não está em base64. Gere de novo pelo passo a passo do README.") from None
        if dados.startswith(b"-----BEGIN") or b"-----BEGIN" in dados[:2000]:
            pem = dados
        else:
            try:
                chave, certificado, outros = pkcs12.load_key_and_certificates(dados, None)
            except ValueError:
                raise EfiErro("EFI_CERTIFICADO não é um .p12 válido do Efí, ou foi copiado pela metade.") from None
            if chave is None or certificado is None:
                raise EfiErro("EFI_CERTIFICADO está sem a chave privada. Baixe um certificado novo no Efí.")
            pem = chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
            pem += b"".join(item.public_bytes(Encoding.PEM) for item in (certificado, *outros))
    try:
        return pem, x509.load_pem_x509_certificate(pem).not_valid_after_utc
    except ValueError:
        raise EfiErro("EFI_CERTIFICADO não contém um certificado legível.") from None


def _contexto(pem: bytes) -> ssl.SSLContext:
    contexto = ssl.create_default_context()
    # O Python só lê o certificado de um arquivo. Ele existe por um instante, e só para este usuário.
    descritor, caminho = tempfile.mkstemp()
    try:
        with os.fdopen(descritor, "wb") as arquivo:
            arquivo.write(pem)
        contexto.load_cert_chain(caminho)
    except ssl.SSLError:
        raise EfiErro("EFI_CERTIFICADO está sem a chave privada ou ela não combina com o certificado.") from None
    finally:
        os.unlink(caminho)
    return contexto


class Efi:
    def __init__(self, config: ConfigEfi, *, transporte: httpx.AsyncBaseTransport | None = None) -> None:
        if config.faltando:
            raise EfiErro("Faltam no Railway: " + ", ".join(f"`{nome}`" for nome in config.faltando))
        if config.ambiente not in ENDERECOS:
            raise EfiErro("`EFI_AMBIENTE` precisa ser `producao` ou `homologacao`.")
        self.config = config
        pem, self.certificado_vence = abrir_certificado(config.certificado)
        opcoes = {"transport": transporte} if transporte else {"verify": _contexto(pem)}
        self._http = httpx.AsyncClient(base_url=ENDERECOS[config.ambiente], timeout=15, **opcoes)
        self._token, self._vale_ate = "", 0.0
        self._entrando = asyncio.Lock()
        self.permissoes: frozenset[str] = frozenset()

    @property
    def homologacao(self) -> bool:
        """Ambiente de teste: o banco finge que tudo até R$ 10,00 foi pago."""
        return self.config.ambiente == "homologacao"

    @property
    def dias_do_certificado(self) -> int:
        return (self.certificado_vence - datetime.now(UTC)).days

    async def fechar(self) -> None:
        await self._http.aclose()

    # Cobranças -------------------------------------------------------------------
    async def criar(self, txid: str, centavos: int, segundos: int, descricao: str) -> Cobranca:
        """Repetir com o mesmo `txid` nunca cria duas cobranças."""
        corpo = {
            "calendario": {"expiracao": segundos},
            "valor": {"original": para_api(centavos)},
            "chave": self.config.chave,
            "solicitacaoPagador": descricao[:140],
        }
        cobranca = _ler(await self._pedir("PUT", f"/v2/cob/{txid}", corpo))
        if cobranca.txid != txid or cobranca.valor != centavos or not cobranca.codigo:
            raise EfiErro("O banco devolveu uma cobrança diferente da que foi pedida.")
        return cobranca

    async def consultar(self, txid: str) -> Cobranca | None:
        """None se o banco não conhece a cobrança."""
        dados = await self._pedir("GET", f"/v2/cob/{txid}", ausente=True)
        return _ler(dados) if dados is not None else None

    async def cancelar(self, txid: str) -> Cobranca:
        """Depois disto, o banco recusa quem tentar pagar."""
        return _ler(await self._pedir("PATCH", f"/v2/cob/{txid}", {"status": REMOVIDA}))

    async def conectar(self) -> frozenset[str]:
        """Entra de novo e devolve as permissões que a chave de acesso tem."""
        self._vale_ate = 0.0
        await self._entrar()
        return self.permissoes

    # Rede ------------------------------------------------------------------------
    async def _entrar(self) -> str:
        async with self._entrando:
            if time.monotonic() >= self._vale_ate:
                resposta = await self._enviar(
                    "POST", "/oauth/token", json={"grant_type": "client_credentials"},
                    auth=(self.config.client_id, self.config.client_secret),
                )
                if resposta.status_code != 200:
                    raise EfiErro(f"O banco recusou as credenciais (HTTP {resposta.status_code}).")
                dados = _json(resposta)
                try:
                    self._token = dados["access_token"]
                    self._vale_ate = time.monotonic() + max(int(dados["expires_in"]) - 60, 30)
                except (KeyError, TypeError, ValueError):
                    raise EfiErro("O banco respondeu a entrada de um jeito inesperado.") from None
                self.permissoes = frozenset(str(dados.get("scope", "")).split())
            return self._token

    async def _pedir(self, metodo: str, caminho: str, corpo: dict | None = None, *, ausente: bool = False) -> dict | None:
        for tentativa in range(2):
            token = await self._entrar()
            resposta = await self._enviar(metodo, caminho, json=corpo, headers={"Authorization": f"Bearer {token}"})
            if resposta.status_code == 401 and tentativa == 0:
                self._vale_ate = 0.0
                continue
            break
        if resposta.status_code == 404 and ausente:
            return None
        if resposta.status_code not in (200, 201):
            raise EfiErro(f"O banco recusou o pedido (HTTP {resposta.status_code}{_motivo(resposta)}).")
        return _json(resposta)

    async def _enviar(self, metodo: str, caminho: str, **opcoes) -> httpx.Response:
        try:
            return await self._http.request(metodo, caminho, **opcoes)
        except httpx.HTTPError as erro:
            raise EfiErro(f"Não consegui falar com o banco ({type(erro).__name__}).") from None


def _json(resposta: httpx.Response) -> dict:
    try:
        dados = resposta.json()
    except ValueError:
        dados = None
    if not isinstance(dados, dict):
        raise EfiErro("O banco respondeu de um jeito inesperado.")
    return dados


def _motivo(resposta: httpx.Response) -> str:
    """Só o nome do erro, que é fixo. O resto da resposta pode repetir dados do pedido."""
    try:
        dados = resposta.json()
        nome = dados.get("nome") or str(dados.get("type", "")).rsplit("/", 1)[-1]
    except (ValueError, AttributeError):
        return ""
    return f", {nome[:60]}" if isinstance(nome, str) and nome.replace("_", "").isalnum() else ""


def _ler(dados: dict) -> Cobranca:
    try:
        recebidos = dados.get("pix") or []
        return Cobranca(
            txid=dados["txid"],
            status=dados["status"],
            valor=de_api(dados["valor"]["original"]),
            chave=dados["chave"],
            codigo=dados.get("pixCopiaECola", ""),
            recebido=sum(de_api(pix["valor"]) for pix in recebidos),
            devolvido=sum(
                de_api(volta["valor"]) for pix in recebidos for volta in pix.get("devolucoes") or [] if volta["status"] == "DEVOLVIDO"
            ),
            e2e=recebidos[0]["endToEndId"] if recebidos else "",
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        raise EfiErro("O banco respondeu uma cobrança de um jeito inesperado.") from None
