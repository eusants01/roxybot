"""O caminho do dinheiro: cria a cobrança, confere no banco e só então libera a venda.

Regras que este arquivo garante:
- uma venda só é confirmada quando o **banco** diz que a cobrança foi paga, no valor e na chave certos;
- ninguém confirma pagamento na mão, nem por comando, botão ou comprovante;
- o mesmo Pix nunca paga dois pedidos, e cada pagamento é anunciado uma vez só;
- cobrança trocada, vencida ou de pedido cancelado é derrubada no banco, para ninguém pagar à toa.
"""

import logging
import secrets
import time
from enum import Enum, auto

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from ..database import Database
from ..models import LojaPagamento, LojaPedido
from .banco import ABERTO, CANCELADO
from .efi import REMOVIDA, Cobranca, Efi, EfiErro

log = logging.getLogger(__name__)

CRIANDO, PENDENTE, DERRUBANDO = "criando", "pendente", "derrubando"
PAGO, ENCERRADO, SUSPEITO = "pago", "encerrado", "suspeito"
# Ainda podem receber dinheiro: a Roxy continua perguntando ao banco.
VIVAS = (CRIANDO, PENDENTE, DERRUBANDO)

VALIDADE = 30 * 60
# Um Pix feito no último segundo pode demorar um pouco para aparecer.
FOLGA = 2 * 60
DEVOLUCAO_ATE = 90 * 86_400


class Achado(Enum):
    NADA = auto()
    PAGOU = auto()
    VENCEU = auto()
    # O banco confirmou, mas algo não bate com o que foi cobrado. Gente precisa olhar.
    SUSPEITO = auto()


class Caixa:
    def __init__(self, database: Database, efi: Efi | None, problema: str = "") -> None:
        self.sessions = database.sessions
        self.efi = efi
        self.problema = problema

    def impedimento(self, *, teste: bool) -> str:
        """Por que não dá para cobrar agora. Vazio se dá."""
        if self.efi is None:
            return "O Pix da loja ainda não está ligado."
        if self.efi.homologacao and not teste:
            # Nesse ambiente o banco finge que tudo foi pago: uma venda real sairia de graça.
            return "O Pix está no modo de testes do banco. Vendas reais só com `EFI_AMBIENTE` em `producao`."
        return ""

    # Consultas -------------------------------------------------------------------
    async def atual(self, pedido_id: int) -> LojaPagamento | None:
        async with self.sessions() as sessao:
            consulta = select(LojaPagamento).where(LojaPagamento.pedido_id == pedido_id)
            return await sessao.scalar(consulta.order_by(LojaPagamento.id.desc()).limit(1))

    async def paga(self, pedido_id: int) -> LojaPagamento | None:
        """A cobrança que pagou o pedido, mesmo que exista outra mais nova."""
        async with self.sessions() as sessao:
            consulta = select(LojaPagamento).where(LojaPagamento.pedido_id == pedido_id, LojaPagamento.estado == PAGO)
            return await sessao.scalar(consulta.order_by(LojaPagamento.id).limit(1))

    async def buscar(self, id_: int) -> LojaPagamento | None:
        async with self.sessions() as sessao:
            return await sessao.get(LojaPagamento, id_)

    async def vivas(self, pedido_id: int | None = None) -> list[LojaPagamento]:
        consulta = select(LojaPagamento).where(LojaPagamento.estado.in_(VIVAS))
        if pedido_id is not None:
            consulta = consulta.where(LojaPagamento.pedido_id == pedido_id)
        async with self.sessions() as sessao:
            return list(await sessao.scalars(consulta.order_by(LojaPagamento.id)))

    async def pagas_recentes(self) -> list[LojaPagamento]:
        """As que ainda podem ser devolvidas pelo app do banco."""
        async with self.sessions() as sessao:
            return list(
                await sessao.scalars(
                    select(LojaPagamento)
                    .where(
                        LojaPagamento.estado == PAGO, LojaPagamento.pago_em >= int(time.time()) - DEVOLUCAO_ATE,
                        LojaPagamento.devolvido < LojaPagamento.valor,
                    )
                    .order_by(LojaPagamento.id)
                )
            )

    async def esquecidas(self) -> list[LojaPagamento]:
        """Pagas, mas com o pedido parado: a Roxy caiu entre uma coisa e outra."""
        async with self.sessions() as sessao:
            return list(
                await sessao.scalars(
                    select(LojaPagamento)
                    .join(LojaPedido, LojaPedido.id == LojaPagamento.pedido_id)
                    .where(LojaPagamento.estado == PAGO, LojaPedido.status.in_((ABERTO, CANCELADO)))
                )
            )

    async def anotar(self, id_: int, **valores) -> None:
        async with self.sessions() as sessao:
            await sessao.execute(update(LojaPagamento).where(LojaPagamento.id == id_).values(**valores))
            await sessao.commit()

    # Cobrança --------------------------------------------------------------------
    async def cobrar(self, pedido: LojaPedido, valor: int, quem: int) -> LojaPagamento:
        """Cria a cobrança no banco. Quem chama derruba a anterior antes."""
        agora = int(time.time())
        pagamento = LojaPagamento(
            pedido_id=pedido.id, txid=secrets.token_hex(16), valor=valor, codigo="", estado=CRIANDO, gerado_por=quem,
            criado_em=agora, vence_em=agora + VALIDADE, devolvido=0,
        )
        async with self.sessions() as sessao:
            sessao.add(pagamento)
            await sessao.commit()
        try:
            cobranca = await self.efi.criar(pagamento.txid, valor, VALIDADE, f"Storeclub, pedido {pedido.id}")
        except EfiErro:
            # Pode ter sido criada sem a resposta chegar: a rotina confere e derruba.
            await self.anotar(pagamento.id, estado=DERRUBANDO)
            raise
        await self.anotar(pagamento.id, estado=PENDENTE, codigo=cobranca.codigo)
        return await self.buscar(pagamento.id)

    async def conferir(self, pagamento: LojaPagamento) -> Achado:
        """Pergunta ao banco e avança a cobrança. Cada mudança é devolvida uma vez só."""
        cobranca = await self.efi.consultar(pagamento.txid)
        if cobranca is None:
            if pagamento.estado != PENDENTE and time.time() > pagamento.criado_em + FOLGA:
                await self._avancar(pagamento, ENCERRADO)
            return Achado.NADA
        if cobranca.paga:
            return await self._receber(pagamento, cobranca)
        if cobranca.status.startswith("REMOVIDA"):
            await self._avancar(pagamento, ENCERRADO)
            return Achado.NADA
        # Ficou pela metade porque a Roxy caiu ao criar: ninguém viu o QR Code.
        incompleta = pagamento.estado == CRIANDO and time.time() > pagamento.criado_em + FOLGA
        if pagamento.estado == DERRUBANDO or incompleta:
            if incompleta:
                await self._avancar(pagamento, DERRUBANDO)
            await self._derrubar(pagamento)
            return Achado.NADA
        if time.time() > pagamento.vence_em + FOLGA:
            venceu = await self._avancar(pagamento, DERRUBANDO)
            try:
                await self._derrubar(pagamento)
            except EfiErro as erro:
                log.warning("Cobrança vencida %s ainda de pé: %s", pagamento.id, erro)
            return Achado.VENCEU if venceu else Achado.NADA
        return Achado.NADA

    async def derrubar(self, pedido_id: int) -> tuple[LojaPagamento, Achado] | None:
        """Impede que as cobranças deste pedido sejam pagas.

        Se uma delas acabou de ser paga, devolve o pagamento: o dinheiro vale mais que o cancelamento.
        Sem resposta do banco, a rotina continua tentando.
        """
        for pagamento in await self.vivas(pedido_id):
            await self._avancar(pagamento, DERRUBANDO)
            pagamento = await self.buscar(pagamento.id)
            try:
                achado = await self.conferir(pagamento)
            except EfiErro as erro:
                log.warning("Cobrança do pedido %s ainda de pé: %s", pedido_id, erro)
                continue
            if achado is not Achado.NADA:
                return pagamento, achado
        return None

    async def _derrubar(self, pagamento: LojaPagamento) -> None:
        cobranca = await self.efi.cancelar(pagamento.txid)
        if cobranca.status == REMOVIDA:
            await self._avancar(pagamento, ENCERRADO)

    async def _receber(self, pagamento: LojaPagamento, cobranca: Cobranca) -> Achado:
        certo = (
            cobranca.txid == pagamento.txid
            and cobranca.valor == pagamento.valor
            and cobranca.chave.casefold() == self.efi.config.chave.casefold()
            # A lista de Pix pode não vir; se vier, precisa cobrir o valor.
            and (not cobranca.e2e or cobranca.recebido >= pagamento.valor)
        )
        estado = PAGO if certo else SUSPEITO
        if not await self._avancar(pagamento, estado, pago_em=int(time.time()), e2e=cobranca.e2e or None):
            return Achado.NADA
        # O Pix pode ter virado suspeito na gravação: vale o que ficou no banco de dados.
        return Achado.PAGOU if (await self.buscar(pagamento.id)).estado == PAGO else Achado.SUSPEITO

    async def _avancar(self, pagamento: LojaPagamento, estado: str, **valores) -> bool:
        """True para quem mudou primeiro. Com dois bots no ar durante um deploy, só um anuncia."""
        async with self.sessions() as sessao:
            try:
                resultado = await sessao.execute(
                    update(LojaPagamento)
                    .where(LojaPagamento.id == pagamento.id, LojaPagamento.estado.in_(VIVAS), LojaPagamento.estado != estado)
                    .values(estado=estado, **valores)
                )
                await sessao.commit()
            except IntegrityError:
                # O mesmo Pix já pagou outra cobrança.
                await sessao.rollback()
                log.error("Pix repetido na cobrança %s", pagamento.id)
                return await self._avancar(pagamento, SUSPEITO, pago_em=int(time.time())) if estado == PAGO else False
            return resultado.rowcount == 1

    # Devolução -------------------------------------------------------------------
    async def devolucao(self, pagamento: LojaPagamento) -> int:
        """Quanto foi devolvido desde a última conferência. A devolução em si é feita no app do banco."""
        cobranca = await self.efi.consultar(pagamento.txid)
        novo = (cobranca.devolvido if cobranca else 0) - pagamento.devolvido
        if novo <= 0:
            return 0
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(LojaPagamento)
                .where(LojaPagamento.id == pagamento.id, LojaPagamento.devolvido == pagamento.devolvido)
                .values(devolvido=cobranca.devolvido)
            )
            await sessao.commit()
            return novo if resultado.rowcount == 1 else 0
