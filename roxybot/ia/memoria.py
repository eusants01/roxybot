"""Memória da Roxy no banco: falas, lembranças, resumos, vínculos, ensinamentos, lembretes e gastos."""

import re
import time
import unicodedata
from dataclasses import dataclass

from sqlalchemy import delete, func, or_, select, update

from ..database import Database
from ..models import IAAjuste, IAEstado, IAFala, IAFato, IAFatoPublico, IALembrete, IAPessoa, IAResumo, IAUso

DIA = 24 * 3600
MAX_FATOS_PESSOA = 60
MAX_ENSINAMENTOS = 120
MAX_LEMBRETES = 10
GUARDAR_FALAS = 3 * DIA
# Canais liberados para os membros, separados por vírgula, na tabela de ajustes.
CANAIS_PUBLICOS = "canais_publicos"
# O rancor esfria sozinho, um ponto a cada dois dias.
RANCOR_ESFRIA = 2 * DIA
# Uma conversa vira resumo quando esfria ou quando fica longa.
RESUMO_PARADA = 10 * 60
RESUMO_MINIMO = 2
RESUMO_MAXIMO = 14

# Segunda barreira, além da instrução dada ao modelo: na dúvida, ela não guarda.
PRIVADO = re.compile(
    r"\b(?:senha|token|cpf|rg|cart[aã]o|pix|sal[aá]rio|d[ií]vida\w*|endere[cç]o|telefone|whats\w*|e-?mail|"
    r"depress\w*|ansiedade|autis\w*|tdah|bipolar|doen[cç]a\w*|diagn[oó]stic\w*|rem[eé]dio\w*|terapia|psic[oó]log\w*|"
    r"gr[aá]vid\w*|suic[ií]\w*|automutil\w*|igreja|evang[eé]lic\w*|cat[oó]lic\w*|umband\w*|candombl\w*|ate[ui]\w*|"
    r"religi\w*|pol[ií]tic\w*|partido|esquerdista|direitista|gay|l[eé]sbica|bissexual|trans|sexual\w*|"
    r"abus\w*|agress\w*|pres[oa]|crime\w*)\b|\d{8,}|\S+@\S+\.\S+",
    re.IGNORECASE,
)


def e_privado(texto: str) -> bool:
    return PRIVADO.search(texto) is not None


def palavras(texto: str) -> set[str]:
    """Palavras sem acento e com mais de três letras, para comparar assuntos."""
    simples = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return {palavra[:7] for palavra in re.findall(r"[a-z0-9]{4,}", simples)}


def rancor_atual(linha: IAPessoa) -> int:
    return max(0, linha.rancor - (int(time.time()) - linha.rancor_em) // RANCOR_ESFRIA)


@dataclass(slots=True)
class Vinculo:
    carinho: int = 1
    rancor: int = 0
    motivo: str = ""
    memoria: bool = True


@dataclass(slots=True)
class Gasto:
    respostas: int = 0
    entrada: int = 0
    cache: int = 0
    saida: int = 0
    buscas: int = 0
    custo: float = 0.0


class Memoria:
    def __init__(self, database: Database) -> None:
        self.sessions = database.sessions

    # Liga e desliga -------------------------------------------------------------
    async def ligada(self, servidor: int) -> bool:
        async with self.sessions() as sessao:
            estado = await sessao.get(IAEstado, servidor)
        return estado is None or estado.ligada

    async def definir_ligada(self, servidor: int, ligada: bool) -> None:
        async with self.sessions() as sessao:
            await sessao.merge(IAEstado(guild_id=servidor, ligada=ligada))
            await sessao.commit()

    async def ajustes(self, servidor: int) -> dict[str, str]:
        async with self.sessions() as sessao:
            linhas = await sessao.execute(
                select(IAAjuste.chave, IAAjuste.valor).where(IAAjuste.guild_id == servidor)
            )
            return {chave: valor for chave, valor in linhas}

    async def ajustar(self, servidor: int, **valores: str) -> None:
        async with self.sessions() as sessao:
            for chave, valor in valores.items():
                await sessao.merge(IAAjuste(guild_id=servidor, chave=chave, valor=valor))
            await sessao.commit()

    async def canais_publicos(self) -> dict[int, set[int]]:
        """Canais liberados de cada servidor."""
        async with self.sessions() as sessao:
            linhas = await sessao.execute(
                select(IAAjuste.guild_id, IAAjuste.valor).where(IAAjuste.chave == CANAIS_PUBLICOS)
            )
            return {servidor: {int(canal) for canal in valor.split(",") if canal} for servidor, valor in linhas}

    async def definir_canais_publicos(self, servidor: int, canais: set[int]) -> None:
        await self.ajustar(servidor, **{CANAIS_PUBLICOS: ",".join(map(str, sorted(canais)))})

    # Falas ----------------------------------------------------------------------
    async def guardar_fala(
        self, servidor: int, canal: int, pessoa: int, nome: str, pergunta: str, resposta: str, *, resumir: bool
    ) -> None:
        async with self.sessions() as sessao:
            sessao.add(
                IAFala(
                    guild_id=servidor, channel_id=canal, user_id=pessoa, nome=nome[:100], pergunta=pergunta,
                    resposta=resposta, criado_em=int(time.time()), resumida=not resumir,
                )
            )
            await sessao.commit()

    async def falas_recentes(self, canal: int, *, desde: int, limite: int) -> list[IAFala]:
        async with self.sessions() as sessao:
            falas = await sessao.scalars(
                select(IAFala)
                .where(IAFala.channel_id == canal, IAFala.criado_em >= desde)
                .order_by(IAFala.id.desc())
                .limit(limite)
            )
            return list(falas)[::-1]

    async def limpar_antigas(self) -> None:
        async with self.sessions() as sessao:
            await sessao.execute(delete(IAFala).where(IAFala.criado_em < int(time.time()) - GUARDAR_FALAS))
            await sessao.commit()

    # Lembranças e ensinamentos --------------------------------------------------
    async def fatos(self, servidor: int, pessoa: int | None, *, publico: bool = False) -> list[tuple[int, str]]:
        """Lembranças de alguém ou, com pessoa=None, o que os chefes ensinaram sobre o servidor.

        Com publico=True, só o que pode aparecer nos canais liberados.
        """
        dono = IAFato.user_id.is_(None) if pessoa is None else IAFato.user_id == pessoa
        if publico:
            dono &= IAFato.id.in_(select(IAFatoPublico.fato_id))
        async with self.sessions() as sessao:
            linhas = await sessao.execute(
                select(IAFato.id, IAFato.texto).where(IAFato.guild_id == servidor, dono).order_by(IAFato.id)
            )
            return [(id_, texto) for id_, texto in linhas]

    async def guardar_fato(
        self, servidor: int, pessoa: int | None, texto: str, autor: int, substitui: int | None = None, *,
        publico: bool = False,
    ) -> str:
        """Com publico=True, o fato também vale nos canais liberados. O que vem da gerência fica só lá."""
        texto = " ".join(texto.split())[:500]
        if not texto:
            return "Nada para guardar."
        if pessoa is not None and e_privado(texto):
            return "Recusado: parece informação pessoal sensível. Não foi guardado."
        existentes = await self.fatos(servidor, pessoa)
        repetido = next((id_ for id_, antigo in existentes if texto.casefold() == antigo.casefold()), None)
        if repetido is not None:
            if publico:
                await self.publicar_fato(servidor, pessoa, repetido, True)
            return "Isso já estava guardado."
        # De um canal liberado, não dá para alterar o que foi dito na gerência.
        alteraveis = await self.fatos(servidor, pessoa, publico=True) if publico and pessoa is not None else existentes
        async with self.sessions() as sessao:
            if substitui in {id_ for id_, _ in alteraveis}:
                await sessao.execute(update(IAFato).where(IAFato.id == substitui).values(texto=texto, autor_id=autor))
                await self._marcar(sessao, substitui, publico)
                await sessao.commit()
                return f"Atualizado (#{substitui})."
            if pessoa is None and len(existentes) >= MAX_ENSINAMENTOS:
                return "Recusado: a lista de ensinamentos está cheia. É preciso apagar algum."
            novo = IAFato(guild_id=servidor, user_id=pessoa, texto=texto, autor_id=autor, criado_em=int(time.time()))
            sessao.add(novo)
            await sessao.flush()
            await self._marcar(sessao, novo.id, publico)
            if pessoa is not None and len(existentes) >= MAX_FATOS_PESSOA:
                await sessao.execute(delete(IAFato).where(IAFato.id == existentes[0][0]))
                await self._marcar(sessao, existentes[0][0], False)
            await sessao.commit()
            return f"Guardado (#{novo.id})."

    async def apagar_fato(self, servidor: int, pessoa: int | None, id_: int) -> bool:
        dono = IAFato.user_id.is_(None) if pessoa is None else IAFato.user_id == pessoa
        async with self.sessions() as sessao:
            resultado = await sessao.execute(delete(IAFato).where(IAFato.id == id_, IAFato.guild_id == servidor, dono))
            if resultado.rowcount:
                await self._marcar(sessao, id_, False)
            await sessao.commit()
            return resultado.rowcount > 0

    async def publicar_fato(self, servidor: int, pessoa: int | None, id_: int, publico: bool) -> bool:
        """Libera ou esconde um fato nos canais abertos."""
        if id_ not in {existente for existente, _ in await self.fatos(servidor, pessoa)}:
            return False
        async with self.sessions() as sessao:
            await self._marcar(sessao, id_, publico)
            await sessao.commit()
        return True

    @staticmethod
    async def _marcar(sessao, id_: int, publico: bool) -> None:
        if publico:
            await sessao.merge(IAFatoPublico(fato_id=id_))
        else:
            await sessao.execute(delete(IAFatoPublico).where(IAFatoPublico.fato_id == id_))

    # Resumos --------------------------------------------------------------------
    async def para_resumir(self) -> list[list[IAFala]]:
        """Conversas que esfriaram ou já estão longas, uma lista de falas por canal."""
        async with self.sessions() as sessao:
            canais = await sessao.scalars(
                select(IAFala.channel_id)
                .where(IAFala.resumida.is_(False))
                .group_by(IAFala.channel_id)
                .having(
                    or_(
                        func.count() >= RESUMO_MAXIMO,
                        (func.count() >= RESUMO_MINIMO)
                        & (func.max(IAFala.criado_em) <= int(time.time()) - RESUMO_PARADA),
                    )
                )
            )
            blocos = []
            for canal in list(canais):
                falas = await sessao.scalars(
                    select(IAFala)
                    .where(IAFala.channel_id == canal, IAFala.resumida.is_(False))
                    .order_by(IAFala.id)
                    .limit(RESUMO_MAXIMO)
                )
                blocos.append(list(falas))
            return blocos

    async def guardar_resumo(self, falas: list[IAFala], texto: str) -> None:
        ids = [fala.id for fala in falas]
        pessoas = "," + ",".join(str(pessoa) for pessoa in sorted({fala.user_id for fala in falas})) + ","
        async with self.sessions() as sessao:
            vivas = await sessao.execute(update(IAFala).where(IAFala.id.in_(ids)).values(resumida=True))
            texto = " ".join(texto.split())[:700]
            # Se alguém apagou a própria parte enquanto o resumo era feito, ele não é guardado.
            if texto and vivas.rowcount == len(ids) and not e_privado(texto):
                sessao.add(
                    IAResumo(
                        guild_id=falas[0].guild_id, channel_id=falas[0].channel_id, pessoas=pessoas, texto=texto,
                        criado_em=int(time.time()),
                    )
                )
            await sessao.commit()

    async def resumos(self, canal: int, consulta: str, *, recentes: int, parecidos: int) -> list[tuple[int, str]]:
        """(quando, texto) dos últimos resumos do canal e dos que combinam com o assunto."""
        async with self.sessions() as sessao:
            linhas = await sessao.execute(
                select(IAResumo.criado_em, IAResumo.texto)
                .where(IAResumo.channel_id == canal)
                .order_by(IAResumo.id.desc())
                .limit(500)
            )
            todos = [(quando, texto) for quando, texto in linhas]
        busca = palavras(consulta)
        pontos = [(len(busca & palavras(texto)), quando, texto) for quando, texto in todos[recentes:]]
        melhores = sorted((item for item in pontos if item[0]), reverse=True)[:parecidos]
        return sorted([*todos[:recentes], *((quando, texto) for _, quando, texto in melhores)])

    # Vínculo --------------------------------------------------------------------
    async def vinculo(self, servidor: int, pessoa: int) -> Vinculo:
        async with self.sessions() as sessao:
            linha = await sessao.get(IAPessoa, (servidor, pessoa))
        if linha is None:
            return Vinculo()
        rancor = rancor_atual(linha)
        return Vinculo(linha.carinho, rancor, linha.motivo if rancor else "", linha.memoria)

    async def mudar_vinculo(self, servidor: int, pessoa: int, *, carinho: int, rancor: int, motivo: str) -> None:
        motivo = " ".join(motivo.split())[:150]
        async with self.sessions() as sessao:
            linha = await self._pessoa(sessao, servidor, pessoa)
            linha.carinho = min(5, max(0, linha.carinho + max(-2, min(2, carinho))))
            # Só mexe no relógio do rancor quando o rancor muda; senão, papo bom o impediria de esfriar.
            if rancor:
                linha.rancor = min(5, max(0, rancor_atual(linha) + max(-2, min(2, rancor))))
                linha.rancor_em = int(time.time())
                if rancor > 0 and motivo and not e_privado(motivo):
                    linha.motivo = motivo
            await sessao.commit()

    async def definir_memoria(self, servidor: int, pessoa: int, ligada: bool) -> None:
        async with self.sessions() as sessao:
            linha = await self._pessoa(sessao, servidor, pessoa)
            linha.memoria = ligada
            await sessao.commit()

    @staticmethod
    async def _pessoa(sessao, servidor: int, pessoa: int) -> IAPessoa:
        linha = await sessao.get(IAPessoa, (servidor, pessoa))
        if linha is None:
            padrao = Vinculo()
            linha = IAPessoa(
                guild_id=servidor, user_id=pessoa, carinho=padrao.carinho, rancor=padrao.rancor, motivo="",
                memoria=padrao.memoria, rancor_em=int(time.time()),
            )
            sessao.add(linha)
        return linha

    async def esquecer_pessoa(self, servidor: int, pessoa: int) -> None:
        """Apaga lembranças, falas, vínculo e todo resumo de conversa em que a pessoa esteve."""
        async with self.sessions() as sessao:
            seus = select(IAFato.id).where(IAFato.guild_id == servidor, IAFato.user_id == pessoa)
            await sessao.execute(delete(IAFatoPublico).where(IAFatoPublico.fato_id.in_(seus)))
            for tabela in (IAFato, IAFala, IAPessoa):
                await sessao.execute(delete(tabela).where(tabela.guild_id == servidor, tabela.user_id == pessoa))
            await sessao.execute(
                delete(IAResumo).where(IAResumo.guild_id == servidor, IAResumo.pessoas.contains(f",{pessoa},"))
            )
            await sessao.commit()

    # Lembretes ------------------------------------------------------------------
    async def criar_lembrete(self, servidor: int, canal: int, pessoa: int, texto: str, quando: int) -> bool:
        async with self.sessions() as sessao:
            total = await sessao.scalar(
                select(func.count()).select_from(IALembrete).where(IALembrete.user_id == pessoa)
            )
            if total >= MAX_LEMBRETES:
                return False
            sessao.add(IALembrete(guild_id=servidor, channel_id=canal, user_id=pessoa, texto=texto, quando=quando))
            await sessao.commit()
            return True

    async def lembretes_vencidos(self) -> list[IALembrete]:
        async with self.sessions() as sessao:
            return list(await sessao.scalars(select(IALembrete).where(IALembrete.quando <= int(time.time())).limit(20)))

    async def apagar_lembrete(self, id_: int) -> None:
        async with self.sessions() as sessao:
            await sessao.execute(delete(IALembrete).where(IALembrete.id == id_))
            await sessao.commit()

    # Gastos ---------------------------------------------------------------------
    async def gasto(self, dia: str) -> Gasto:
        async with self.sessions() as sessao:
            uso = await sessao.get(IAUso, dia)
        if uso is None:
            return Gasto()
        return Gasto(uso.respostas, uso.entrada, uso.cache, uso.saida, uso.buscas, uso.custo)

    async def gasto_do_mes(self, mes: str) -> tuple[int, float]:
        """(respostas, dólares) de um mês, como "2027-01"."""
        async with self.sessions() as sessao:
            linha = await sessao.execute(
                select(func.coalesce(func.sum(IAUso.respostas), 0), func.coalesce(func.sum(IAUso.custo), 0.0)).where(
                    IAUso.dia.startswith(mes)
                )
            )
            respostas, custo = linha.one()
            return int(respostas), float(custo)

    async def somar_gasto(self, dia: str, novo: Gasto) -> None:
        async with self.sessions() as sessao:
            uso = await sessao.get(IAUso, dia, with_for_update=True)
            if uso is None:
                uso = IAUso(dia=dia, respostas=0, entrada=0, cache=0, saida=0, buscas=0, custo=0.0)
                sessao.add(uso)
            for campo in ("respostas", "entrada", "cache", "saida", "buscas", "custo"):
                setattr(uso, campo, getattr(uso, campo) + getattr(novo, campo))
            await sessao.commit()
