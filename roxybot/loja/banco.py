"""Pedidos, cupons e produtos no banco."""

import time
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from ..database import Database
from ..models import LojaAceite, LojaAjuste, LojaCupom, LojaPedido, LojaProduto, StoreclubCouponUse

# aberto → pago (o banco confirmou) → concluido (entregue). Ou cancelado, antes de pagar, ou devolvido, depois.
ABERTO, PAGO, CONCLUIDO, CANCELADO, DEVOLVIDO = "aberto", "pago", "concluido", "cancelado", "devolvido"
ANDAMENTO = (ABERTO, PAGO)
VENDIDO = (PAGO, CONCLUIDO, DEVOLVIDO)
RESERVADO, USADO, LIVRE = "reserved", "redeemed", "released"
DIA = 86_400


@dataclass(slots=True)
class Resumo:
    """Números das vendas concluídas em um período."""

    vendas: int = 0
    total: int = 0
    descontos: int = 0
    abertos: int = 0
    cancelados: int = 0
    devolvidos: int = 0
    a_entregar: int = 0
    notas: list[int] = field(default_factory=list)
    vendedores: dict[int, list[int]] = field(default_factory=dict)
    produtos: dict[str, int] = field(default_factory=dict)
    cupons: dict[str, int] = field(default_factory=dict)


class Loja:
    def __init__(self, database: Database) -> None:
        self.sessions = database.sessions

    # Ajustes ---------------------------------------------------------------------
    async def ajuste(self, servidor: int, chave: str) -> str:
        async with self.sessions() as sessao:
            linha = await sessao.get(LojaAjuste, (servidor, chave))
            return linha.valor if linha else ""

    async def ajustar(self, servidor: int, chave: str, valor: str) -> None:
        async with self.sessions() as sessao:
            await sessao.merge(LojaAjuste(guild_id=servidor, chave=chave, valor=valor))
            await sessao.commit()

    # Cupons ----------------------------------------------------------------------
    async def cupons(self, servidor: int, *, so_publicos: bool = False) -> list[LojaCupom]:
        """Cupons que ainda valem, sem os vencidos e esgotados quando é para mostrar aos membros."""
        async with self.sessions() as sessao:
            consulta = select(LojaCupom).where(LojaCupom.guild_id == servidor, LojaCupom.ativo.is_(True))
            lista = list(await sessao.scalars(consulta.order_by(LojaCupom.codigo)))
        if not so_publicos:
            return lista
        return [
            cupom
            for cupom in lista
            if cupom.publico and not vencido(cupom) and (not cupom.limite or await self.usos(cupom) < cupom.limite)
        ]

    async def cupom(self, servidor: int, codigo: str) -> LojaCupom | None:
        async with self.sessions() as sessao:
            return await sessao.scalar(
                select(LojaCupom).where(
                    LojaCupom.guild_id == servidor, LojaCupom.codigo == codigo, LojaCupom.ativo.is_(True)
                )
            )

    async def salvar_cupom(
        self, servidor: int, codigo: str, desconto: int, limite: int, vence_em: int | None, publico: bool, autor: int
    ) -> bool:
        """Cria ou atualiza. Devolve True se é novo. Um código removido volta do zero: todos podem usar outra vez."""
        async with self.sessions() as sessao:
            cupom = await sessao.scalar(
                select(LojaCupom).where(LojaCupom.guild_id == servidor, LojaCupom.codigo == codigo)
            )
            novo = cupom is None or not cupom.ativo
            if cupom is None:
                cupom = LojaCupom(guild_id=servidor, codigo=codigo)
                sessao.add(cupom)
            elif novo:
                await sessao.execute(
                    update(StoreclubCouponUse)
                    .where(_uso(servidor, codigo), StoreclubCouponUse.status == USADO)
                    .values(status=LIVRE)
                )
            cupom.desconto, cupom.limite, cupom.vence_em, cupom.publico = desconto, limite, vence_em, publico
            cupom.ativo, cupom.criado_por = True, autor
            await sessao.commit()
            return novo

    async def remover_cupom(self, servidor: int, codigo: str) -> bool:
        """Ninguém mais usa. Os pedidos já abertos com ele mantêm o desconto combinado."""
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(LojaCupom)
                .where(LojaCupom.guild_id == servidor, LojaCupom.codigo == codigo, LojaCupom.ativo.is_(True))
                .values(ativo=False)
            )
            await sessao.commit()
            return resultado.rowcount == 1

    async def criar_primeiro_cupom(self, servidor: int, codigo: str, desconto: int) -> None:
        """Só na primeira vez. Depois disso, quem manda é o painel, mesmo que removam todos."""
        async with self.sessions() as sessao:
            if await sessao.scalar(select(func.count()).select_from(LojaCupom).where(LojaCupom.guild_id == servidor)):
                return
        await self.salvar_cupom(servidor, codigo, desconto, 0, None, True, 0)

    async def usos(self, cupom: LojaCupom) -> int:
        """Usados mais reservados em pedidos abertos."""
        async with self.sessions() as sessao:
            return await sessao.scalar(
                select(func.count())
                .select_from(StoreclubCouponUse)
                .where(_uso(cupom.guild_id, cupom.codigo), StoreclubCouponUse.status != LIVRE)
            )

    async def problema_do_cupom(self, servidor: int, pessoa: int, codigo: str) -> str:
        """Por que esta pessoa não pode usar o cupom. Vazio se pode."""
        cupom = await self.cupom(servidor, codigo)
        if cupom is None:
            return "esse código não existe"
        if vencido(cupom):
            return "esse cupom já venceu"
        async with self.sessions() as sessao:
            uso = await sessao.scalar(
                select(StoreclubCouponUse.status).where(
                    _uso(servidor, codigo), StoreclubCouponUse.user_id == pessoa
                )
            )
        if uso == USADO:
            return "você já usou esse cupom"
        if uso == RESERVADO:
            return "esse cupom já está em outro pedido seu"
        if cupom.limite and await self.usos(cupom) >= cupom.limite:
            return "esse cupom esgotou"
        return ""

    async def reservar(self, servidor: int, pessoa: int, codigo: str, canal: int) -> bool:
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(StoreclubCouponUse)
                .where(
                    _uso(servidor, codigo), StoreclubCouponUse.user_id == pessoa, StoreclubCouponUse.status == LIVRE
                )
                .values(status=RESERVADO, ticket_channel_id=canal)
            )
            if resultado.rowcount != 1:
                sessao.add(
                    StoreclubCouponUse(
                        guild_id=servidor, user_id=pessoa, coupon_code=codigo, status=RESERVADO, ticket_channel_id=canal
                    )
                )
            try:
                await sessao.commit()
            except IntegrityError:
                return False
            return True

    # Produtos --------------------------------------------------------------------
    async def produtos(self, servidor: int) -> list[LojaProduto]:
        async with self.sessions() as sessao:
            consulta = select(LojaProduto).where(LojaProduto.guild_id == servidor, LojaProduto.ativo.is_(True))
            return list(await sessao.scalars(consulta.order_by(LojaProduto.nome)))

    async def produto(self, servidor: int, id_: int) -> LojaProduto | None:
        async with self.sessions() as sessao:
            produto = await sessao.get(LojaProduto, id_)
            return produto if produto and produto.guild_id == servidor and produto.ativo else None

    async def salvar_produto(self, servidor: int, nome: str, preco: int | None, descricao: str) -> bool:
        """Cria ou, se já houver um com o mesmo nome, atualiza. Devolve True se é novo."""
        async with self.sessions() as sessao:
            atual = next((p for p in await self.produtos(servidor) if p.nome.casefold() == nome.casefold()), None)
            if atual is None:
                sessao.add(LojaProduto(guild_id=servidor, nome=nome, preco=preco, descricao=descricao, ativo=True))
            else:
                await sessao.execute(
                    update(LojaProduto)
                    .where(LojaProduto.id == atual.id)
                    .values(nome=nome, preco=preco, descricao=descricao)
                )
            await sessao.commit()
            return atual is None

    async def remover_produto(self, servidor: int, id_: int) -> bool:
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(LojaProduto)
                .where(LojaProduto.id == id_, LojaProduto.guild_id == servidor, LojaProduto.ativo.is_(True))
                .values(ativo=False)
            )
            await sessao.commit()
            return resultado.rowcount == 1

    # Pedidos ---------------------------------------------------------------------
    async def abrir(
        self, servidor: int, pessoa: int, canal: int, produto: str, detalhes: str, preco: int | None, *, teste: bool
    ) -> LojaPedido:
        pedido = LojaPedido(
            guild_id=servidor, user_id=pessoa, channel_id=canal, produto=produto, detalhes=detalhes, preco=preco,
            cupom="", desconto=0, status=ABERTO, teste=teste, lembrado=False, criado_em=int(time.time()),
        )
        async with self.sessions() as sessao:
            sessao.add(pedido)
            await sessao.commit()
        return pedido

    async def pedido(self, id_: int) -> LojaPedido | None:
        async with self.sessions() as sessao:
            return await sessao.get(LojaPedido, id_)

    async def em_andamento(self, servidor: int | None = None, pessoa: int | None = None) -> list[LojaPedido]:
        """Esperando pagamento ou entrega."""
        consulta = select(LojaPedido).where(LojaPedido.status.in_(ANDAMENTO))
        if servidor is not None:
            consulta = consulta.where(LojaPedido.guild_id == servidor)
        if pessoa is not None:
            consulta = consulta.where(LojaPedido.user_id == pessoa)
        async with self.sessions() as sessao:
            return list(await sessao.scalars(consulta.order_by(LojaPedido.id)))

    async def recentes(self, servidor: int, pessoa: int, desde: int) -> int:
        async with self.sessions() as sessao:
            return await sessao.scalar(
                select(func.count())
                .select_from(LojaPedido)
                .where(
                    LojaPedido.guild_id == servidor, LojaPedido.user_id == pessoa, LojaPedido.criado_em >= desde,
                    LojaPedido.teste.is_(False),
                )
            )

    async def do_canal(self, canal: int) -> LojaPedido | None:
        async with self.sessions() as sessao:
            return await sessao.scalar(select(LojaPedido).where(LojaPedido.channel_id == canal))

    async def atualizar(self, id_: int, **valores) -> None:
        async with self.sessions() as sessao:
            await sessao.execute(update(LojaPedido).where(LojaPedido.id == id_).values(**valores))
            await sessao.commit()

    async def mudar(self, pedido: LojaPedido, de: str, para: str, **valores) -> bool:
        """Muda de etapa uma vez só, mesmo com dois cliques ou dois bots, e acerta o cupom na mesma operação."""
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(LojaPedido)
                .where(LojaPedido.id == pedido.id, LojaPedido.status == de)
                .values(status=para, encerrado_em=int(time.time()), **valores)
            )
            if resultado.rowcount != 1:
                return False
            if pedido.cupom and de == ABERTO:
                # Em teste, o cupom volta a ficar livre.
                gasto = para == PAGO and not pedido.teste
                await sessao.execute(
                    update(StoreclubCouponUse)
                    .where(
                        _uso(pedido.guild_id, pedido.cupom), StoreclubCouponUse.user_id == pedido.user_id,
                        StoreclubCouponUse.status == RESERVADO,
                    )
                    .values(status=USADO if gasto else LIVRE)
                )
            await sessao.commit()
            return True

    # Termos ----------------------------------------------------------------------
    async def aceite(self, pedido_id: int) -> LojaAceite | None:
        async with self.sessions() as sessao:
            return await sessao.get(LojaAceite, pedido_id)

    async def aceitar_termos(self, servidor: int, pedido_id: int, versao: str, texto: str) -> None:
        """Guarda também o texto: se os termos mudarem, dá para mostrar o que a pessoa aceitou."""
        async with self.sessions() as sessao:
            await sessao.merge(LojaAjuste(guild_id=servidor, chave=f"termos:{versao}", valor=texto))
            sessao.add(LojaAceite(pedido_id=pedido_id, versao=versao, aceito_em=int(time.time())))
            await sessao.commit()

    async def avaliar(self, id_: int, nota: int, comentario: str) -> bool:
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(LojaPedido)
                .where(LojaPedido.id == id_, LojaPedido.status == CONCLUIDO, LojaPedido.nota.is_(None))
                .values(nota=nota, comentario=comentario)
            )
            await sessao.commit()
            return resultado.rowcount == 1

    async def resumo(self, servidor: int, dias: int) -> Resumo:
        desde, resumo = int(time.time()) - dias * DIA, Resumo()
        async with self.sessions() as sessao:
            pedidos = await sessao.scalars(
                select(LojaPedido).where(
                    LojaPedido.guild_id == servidor, LojaPedido.teste.is_(False),
                    (LojaPedido.encerrado_em >= desde) | LojaPedido.status.in_(ANDAMENTO),
                )
            )
            for pedido in pedidos:
                if pedido.status == ABERTO:
                    resumo.abertos += 1
                    continue
                if pedido.status == CANCELADO:
                    resumo.cancelados += 1
                    continue
                if pedido.status == DEVOLVIDO:
                    resumo.devolvidos += 1
                    continue
                if pedido.status == PAGO:
                    resumo.a_entregar += 1
                valor = pedido.valor or 0
                resumo.vendas += 1
                resumo.total += valor
                if pedido.preco and pedido.preco > valor:
                    resumo.descontos += pedido.preco - valor
                if pedido.nota:
                    resumo.notas.append(pedido.nota)
                if pedido.vendedor_id:
                    resumo.vendedores.setdefault(pedido.vendedor_id, []).append(valor)
                resumo.produtos[pedido.produto] = resumo.produtos.get(pedido.produto, 0) + 1
                if pedido.cupom:
                    resumo.cupons[pedido.cupom] = resumo.cupons.get(pedido.cupom, 0) + 1
        return resumo


def vencido(cupom: LojaCupom) -> bool:
    return cupom.vence_em is not None and cupom.vence_em <= time.time()


def _uso(servidor: int, codigo: str):
    return (StoreclubCouponUse.guild_id == servidor) & (StoreclubCouponUse.coupon_code == codigo)
