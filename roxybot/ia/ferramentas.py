"""O que a Roxy consegue fazer durante a conversa. O modelo pede; este código confere e executa."""

import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands
from sqlalchemy.exc import SQLAlchemyError

from ..database import Database
from ..moderacao.casos import MEDIDAS
from ..utils.membros import achar_cargo, achar_membros, simplificar
from ..utils.texto import nome_limpo, texto_da_mensagem
from . import sotaques
from .memoria import DIA, Memoria

log = logging.getLogger(__name__)
FUSO = ZoneInfo("America/Sao_Paulo")

# Teto por resposta, para ninguém usar a Roxy para encher o canal de notificações.
MAX_MENCOES = 5
MAX_MENCOES_PUBLICO = 2
MAX_SORTEADOS = 10

BUSCA_WEB = {
    "type": "web_search",
    "search_context_size": "low",
    "user_location": {"type": "approximate", "country": "BR", "timezone": "America/Sao_Paulo"},
}


def ferramenta(nome: str, descricao: str, **campos: dict) -> dict:
    return {
        "type": "function",
        "name": nome,
        "description": descricao,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": campos,
            "required": list(campos),
            "additionalProperties": False,
        },
    }


def campo(tipo, descricao: str, **extra) -> dict:
    return {"type": tipo, "description": descricao, **extra}


FERRAMENTAS = [
    BUSCA_WEB,
    ferramenta(
        "lembrar",
        "Guarda um fato leve e duradouro que a pessoa contou sobre si mesma.",
        fato=campo("string", "Frase curta em terceira pessoa."),
        substitui=campo(["integer", "null"], "Número da lembrança que este fato corrige, ou null."),
    ),
    ferramenta(
        "esquecer",
        "Apaga uma lembrança de quem está falando, quando a pessoa pedir.",
        numero=campo("integer", "Número da lembrança no contexto."),
    ),
    ferramenta(
        "buscar_memorias",
        "Procura em conversas antigas deste canal e nas lembranças de quem está falando.",
        assunto=campo("string", "O assunto, em poucas palavras."),
    ),
    ferramenta(
        "aprender",
        "Guarda para sempre uma informação sobre o servidor: regra, cargo, evento, equipe, jeito de funcionar. Só Sants e "
        "Queiroz podem ensinar.",
        informacao=campo("string", "Texto completo e claro, que faça sentido sozinho."),
        substitui=campo(["integer", "null"], "Número do ensinamento que este corrige, ou null."),
        publico=campo("boolean", "true só se pediram que valha também para os membros, nos canais abertos."),
    ),
    ferramenta(
        "desaprender",
        "Apaga um ensinamento sobre o servidor. Só Sants e Queiroz podem pedir.",
        numero=campo("integer", "Número do ensinamento."),
    ),
    ferramenta(
        "mencionar",
        "Prepara a menção que notifica alguém. Use sempre que pedirem para mencionar, marcar, chamar, avisar ou pingar. "
        "Devolve o código <@ID> para você escrever na resposta. Cargos só funcionam se Sants ou Queiroz pedirem.",
        pessoas=campo(
            "array", "Nomes, apelidos ou IDs. 'eu' é quem está falando. Vazio se for só cargo.", items={"type": "string"}
        ),
        cargos=campo("array", "Nomes de cargos. Normalmente vazio.", items={"type": "string"}),
    ),
    ferramenta(
        "pedir_moderacao",
        "Abre um pedido de medida contra alguém. Não aplica nada: publica um cartão com botões, e Sants ou Queiroz confirmam. "
        "Use só quando pedirem com clareza, nunca por piada ou por sua conta. liberar tira um castigo.",
        medida=campo("string", "Qual medida.", enum=list(MEDIDAS)),
        pessoa=campo("string", "Nome, menção ou ID. Para desbanir ou para quem já saiu, use o ID."),
        motivo=campo("string", "Motivo educado e objetivo, com o que a gerência contou. A pessoa pode ler."),
        minutos=campo("integer", "Duração do castigo, até 40320 (28 dias). 0 nas outras medidas."),
    ),
    ferramenta(
        "ver_ficha",
        "Mostra conta, cargos, castigo atual e histórico de medidas de alguém.",
        pessoa=campo("string", "Nome, menção ou ID."),
    ),
    ferramenta("ver_pedidos", "Lista os pedidos de moderação que esperam decisão."),
    ferramenta(
        "ver_parcerias",
        "Mostra as propostas de parceria abertas ou, com o número, tudo sobre uma: dados, conferência do convite e leitura. "
        "Aprovar ou recusar é só pelos botões do cartão.",
        numero=campo(["integer", "null"], "Número da proposta, ou null para listar as abertas."),
    ),
    ferramenta(
        "ver_relatorio",
        "Resumo de entradas, saídas, impulsos e moderação do servidor.",
        dias=campo("integer", "Período, de 1 a 90. Uma semana é 7."),
    ),
    ferramenta(
        "mudar_sotaque",
        "Troca o seu sotaque de vez. Só Sants e Queiroz podem pedir.",
        sotaque=campo(
            "string",
            "neutro tira o sotaque; surpresa sorteia um por dia.",
            enum=[sotaques.NEUTRO, sotaques.SURPRESA, *sotaques.SOTAQUES],
        ),
        intensidade=campo("string", "Padrão medio.", enum=list(sotaques.INTENSIDADES)),
    ),
    ferramenta(
        "sortear",
        "Sorteio aleatório de verdade. opcoes: sorteia entre a lista enviada (serve para dado e cara ou coroa). Os outros "
        "sorteiam pessoas, sem bots: membros do servidor, boosters, quem está em call agora ou quem tem um cargo.",
        entre=campo("string", "De onde sortear.", enum=["opcoes", "membros", "boosters", "call", "cargo"]),
        opcoes=campo("array", "Só para opcoes; senão, vazio.", items={"type": "string"}),
        cargo=campo(["string", "null"], "Nome do cargo, só para cargo."),
        quantidade=campo("integer", "Quantos sair, de 1 a 10. Padrão 1."),
    ),
    ferramenta(
        "criar_lembrete",
        "Agenda um aviso neste canal, que menciona a pessoa na hora. Preencha em_minutos OU quando, e null no outro.",
        texto=campo("string", "Do que lembrar, em até 200 caracteres."),
        para=campo(["string", "null"], "Nome de quem deve ser avisado, ou null se for quem está falando."),
        em_minutos=campo(["integer", "null"], "Para pedidos como 'daqui a 20 minutos'."),
        quando=campo(["string", "null"], "Data e hora de Brasília, AAAA-MM-DDTHH:MM."),
    ),
    ferramenta(
        "criar_enquete",
        "Publica uma enquete do Discord neste canal, quando pedirem.",
        pergunta=campo("string", "Até 300 caracteres."),
        opcoes=campo("array", "De 2 a 10, com até 55 caracteres.", items={"type": "string"}),
        horas=campo("integer", "Duração de 1 a 168. Padrão 24."),
        multipla=campo("boolean", "Se cada pessoa pode marcar mais de uma."),
    ),
    ferramenta(
        "ver_servidor",
        "Consulta dados atuais do servidor. geral: membros, impulsos e idade. canais: lista por categoria. cargos: cargos e "
        "quantas pessoas têm. boosters: quem impulsiona. eventos: agenda. calls: quem está em cada call agora. movimento: entradas e "
        "saídas registradas. membro: entrada e cargos de alguém.",
        assunto=campo(
            "string",
            "O que consultar.",
            enum=["geral", "canais", "cargos", "boosters", "eventos", "calls", "movimento", "membro"],
        ),
        membro=campo(["string", "null"], "Nome, menção ou ID, só para o assunto membro."),
    ),
    ferramenta(
        "ler_canal",
        "Lê as últimas mensagens deste canal. Use só quando pedirem um resumo ou perguntarem o que rolou ou foi dito.",
        quantidade=campo("integer", "De 10 a 100."),
    ),
]

# Nos canais liberados ela conversa, brinca e organiza, mas não mexe em nada interno.
PUBLICAS = {
    "lembrar", "esquecer", "buscar_memorias", "mencionar", "sortear", "criar_lembrete", "criar_enquete", "ver_servidor",
    "ler_canal",
}
FERRAMENTAS_PUBLICAS = [item for item in FERRAMENTAS if item is BUSCA_WEB or item["name"] in PUBLICAS]


@dataclass(slots=True)
class Ferramentas:
    """Executa os pedidos do modelo em nome de quem mandou a mensagem."""

    mensagem: discord.Message
    memoria: Memoria
    database: Database
    chefe: bool
    bot: commands.Bot
    # Canal liberado para os membros.
    publico: bool = False
    # Quem a resposta pode notificar: só o que a ferramenta mencionar liberou.
    pessoas_liberadas: set[int] = field(default_factory=set)
    cargos_liberados: set[int] = field(default_factory=set)

    async def executar(self, nome: str, dados: dict) -> str:
        acoes: dict[str, Callable[[dict], Awaitable[str]]] = {
            "lembrar": self._lembrar,
            "esquecer": self._esquecer,
            "buscar_memorias": self._buscar_memorias,
            "aprender": self._aprender,
            "desaprender": self._desaprender,
            "mencionar": self._mencionar,
            "pedir_moderacao": self._pedir_moderacao,
            "ver_ficha": self._ver_ficha,
            "ver_pedidos": self._ver_pedidos,
            "ver_relatorio": self._ver_relatorio,
            "ver_parcerias": self._ver_parcerias,
            "mudar_sotaque": self._mudar_sotaque,
            "sortear": self._sortear,
            "criar_lembrete": self._criar_lembrete,
            "criar_enquete": self._criar_enquete,
            "ver_servidor": self._ver_servidor,
            "ler_canal": self._ler_canal,
        }
        acao = acoes.get(nome)
        if acao is None or (self.publico and nome not in PUBLICAS):
            return "Essa ferramenta não existe aqui."
        try:
            return await acao(dados)
        except (SQLAlchemyError, OSError, discord.HTTPException, KeyError, ValueError, TypeError):
            log.exception("Falha na ferramenta %s da Roxy", nome)
            return "Falhou. Não diga que deu certo."

    @property
    def _servidor(self) -> discord.Guild:
        return self.mensagem.guild

    @property
    def _pessoa(self) -> int:
        return self.mensagem.author.id

    async def _lembrar(self, dados: dict) -> str:
        if not (await self.memoria.vinculo(self._servidor.id, self._pessoa)).memoria:
            return "Recusado: a pessoa desligou a memória. Ela pode religar com !memorias ligar."
        return await self.memoria.guardar_fato(
            self._servidor.id, self._pessoa, dados["fato"], self._pessoa, dados.get("substitui"), publico=self.publico
        )

    async def _esquecer(self, dados: dict) -> str:
        apagou = await self.memoria.apagar_fato(self._servidor.id, self._pessoa, int(dados["numero"]))
        return "Apagado." if apagou else "Essa pessoa não tem lembrança com esse número."

    async def _buscar_memorias(self, dados: dict) -> str:
        fatos = await self.memoria.fatos(self._servidor.id, self._pessoa, publico=self.publico)
        resumos = await self.memoria.resumos(self.mensagem.channel.id, dados["assunto"], recentes=0, parecidos=6)
        linhas = [f"Lembrança #{id_}: {texto}" for id_, texto in fatos]
        linhas += [f"{datetime.fromtimestamp(quando, FUSO):%d/%m/%Y}: {texto}" for quando, texto in resumos]
        return "\n".join(linhas) or "Nada guardado sobre isso."

    async def _aprender(self, dados: dict) -> str:
        if not self.chefe:
            return "Recusado: só Sants e Queiroz podem ensinar sobre o servidor."
        publico = bool(dados.get("publico"))
        resultado = await self.memoria.guardar_fato(
            self._servidor.id, None, dados["informacao"], self._pessoa, dados.get("substitui"), publico=publico
        )
        if publico and not resultado.startswith("Recusado"):
            return f"{resultado} Vale também nos canais abertos."
        return f"{resultado} Fica só na gerência." if resultado.startswith(("Guardado", "Atualizado")) else resultado

    async def _desaprender(self, dados: dict) -> str:
        if not self.chefe:
            return "Recusado: só Sants e Queiroz podem apagar ensinamentos."
        apagou = await self.memoria.apagar_fato(self._servidor.id, None, int(dados["numero"]))
        return "Apagado." if apagou else "Não existe ensinamento com esse número."

    def _achar_pessoa(self, busca: str) -> discord.Member | str:
        """O membro, ou a explicação de por que não deu para saber quem é."""
        if simplificar(busca) in ("eu", "mim", "me", "eu mesmo", "eu mesma"):
            return self.mensagem.author
        achados = achar_membros(self._servidor, busca)
        if not achados:
            return f"Não encontrei ninguém chamado {busca!r} no servidor."
        if len(achados) > 1:
            nomes = ", ".join(f"{nome_limpo(membro)} ({membro.name})" for membro in achados[:8])
            return f"Tem mais de uma pessoa para {busca!r}: {nomes}. Pergunte qual é."
        return achados[0]

    async def _mencionar(self, dados: dict) -> str:
        linhas = []
        maximo = MAX_MENCOES_PUBLICO if self.publico else MAX_MENCOES
        for busca in dados["pessoas"]:
            if len(self.pessoas_liberadas) >= maximo:
                linhas.append(f"Recusado: no máximo {maximo} pessoas por mensagem.")
                break
            achado = self._achar_pessoa(busca)
            if isinstance(achado, str):
                linhas.append(achado)
            elif achado.id == self._servidor.me.id:
                linhas.append("Essa é você mesma. Não dá para se mencionar.")
            else:
                self.pessoas_liberadas.add(achado.id)
                linhas.append(f"{nome_limpo(achado)}: escreva <@{achado.id}>")
                if not self.mensagem.channel.permissions_for(achado).view_channel:
                    linhas.append(f"Aviso: {nome_limpo(achado)} não vê este canal, então não vai receber. Conte isso.")
        for busca in dados["cargos"]:
            linhas.append(self._mencionar_cargo(busca))
        return "\n".join(linhas) or "Faltou dizer quem mencionar."

    def _mencionar_cargo(self, busca: str) -> str:
        if not self.chefe or self.publico:
            return "Recusado: cargos, só Sants e Queiroz podem pedir, e na gerência."
        cargo = achar_cargo(self._servidor, busca)
        if cargo is None:
            return f"Não achei um cargo único para {busca!r}."
        if not (cargo.mentionable or self.mensagem.channel.permissions_for(self._servidor.me).mention_everyone):
            return f"O Discord não me deixa notificar o cargo {cargo.name}: ele não está marcado como mencionável."
        self.cargos_liberados.add(cargo.id)
        return f"{cargo.name}: escreva <@&{cargo.id}>"

    async def _achar_qualquer(self, busca: str) -> discord.Member | discord.User | str:
        """Como _achar_pessoa, mas aceita o ID de quem não está no servidor."""
        numero = busca.strip("<@!> ")
        if numero.isdigit() and len(numero) > 15 and self._servidor.get_member(int(numero)) is None:
            try:
                return await self.bot.fetch_user(int(numero))
            except discord.NotFound:
                return "Não existe conta do Discord com esse ID."
        return self._achar_pessoa(busca)

    async def _pedir_moderacao(self, dados: dict) -> str:
        alvo = await self._achar_qualquer(dados["pessoa"])
        if isinstance(alvo, str):
            return alvo
        moderacao = self.bot.get_cog("Moderacao")
        return await moderacao.pedir(
            self._servidor, self.mensagem.author, alvo, dados["medida"], dados["motivo"], int(dados["minutos"])
        )

    async def _ver_ficha(self, dados: dict) -> str:
        alvo = await self._achar_qualquer(dados["pessoa"])
        return alvo if isinstance(alvo, str) else await self.bot.get_cog("Moderacao").texto_ficha(self._servidor, alvo)

    async def _ver_pedidos(self, dados: dict) -> str:
        return await self.bot.get_cog("Moderacao").texto_pendentes(self._servidor)

    async def _ver_parcerias(self, dados: dict) -> str:
        return await self.bot.get_cog("Parcerias").texto_situacao(self._servidor.id, dados.get("numero"))

    async def _ver_relatorio(self, dados: dict) -> str:
        return await self.bot.get_cog("Relatorio").texto(self._servidor, min(90, max(1, int(dados["dias"]))))

    async def _mudar_sotaque(self, dados: dict) -> str:
        if not self.chefe:
            return "Recusado: só Sants e Queiroz trocam o sotaque de vez."
        escolha, intensidade = dados["sotaque"], dados["intensidade"]
        await self.memoria.ajustar(self._servidor.id, sotaque=escolha, intensidade=intensidade)
        hoje = sotaques.do_dia(escolha, datetime.now(FUSO).date())
        return "Trocado. Responda já assim:\n" + sotaques.instrucao(hoje, intensidade)

    async def _sortear(self, dados: dict) -> str:
        entre = dados["entre"]
        if entre == "opcoes":
            candidatos = [" ".join(opcao.split())[:100] for opcao in dados["opcoes"] if opcao.strip()]
        else:
            grupos: dict[str, Callable[[], list[discord.Member]]] = {
                "membros": lambda: self._servidor.members,
                "boosters": lambda: self._servidor.premium_subscribers,
                "call": lambda: [membro for canal in self._servidor.voice_channels for membro in canal.members],
                "cargo": lambda: getattr(achar_cargo(self._servidor, dados.get("cargo") or ""), "members", []),
            }
            candidatos = [f"{nome_limpo(membro)} ({membro.name})" for membro in grupos[entre]() if not membro.bot]
        if not candidatos:
            return "Não há ninguém para sortear aí."
        quantidade = min(MAX_SORTEADOS, len(candidatos), max(1, int(dados["quantidade"])))
        sorteados = secrets.SystemRandom().sample(candidatos, quantidade)
        return f"Sorteado entre {len(candidatos)}: " + ", ".join(sorteados) + ". Para notificar, use mencionar."

    async def _criar_lembrete(self, dados: dict) -> str:
        alvo = self._achar_pessoa(dados["para"]) if dados.get("para") else self.mensagem.author
        if isinstance(alvo, str):
            return alvo
        if self.publico and alvo.id != self._pessoa:
            return "Recusado: neste canal, cada pessoa só cria lembrete para si mesma."
        texto = " ".join(dados["texto"].split())[:200]
        agora = datetime.now(FUSO)
        if dados.get("em_minutos") is not None:
            quando = agora + timedelta(minutes=min(int(dados["em_minutos"]), 527_040))
        elif dados.get("quando"):
            quando = datetime.fromisoformat(dados["quando"]).replace(tzinfo=FUSO)
        else:
            return "Faltou o horário. Pergunte à pessoa."
        if not texto:
            return "Faltou o assunto. Pergunte à pessoa."
        if not agora < quando <= agora + timedelta(days=366):
            return "Recusado: a data já passou ou está a mais de um ano. Confira com a pessoa."
        criado = await self.memoria.criar_lembrete(
            self._servidor.id, self.mensagem.channel.id, alvo.id, texto, int(quando.timestamp())
        )
        if not criado:
            return f"Recusado: {nome_limpo(alvo)} já tem 10 lembretes na fila."
        return f"Lembrete para {nome_limpo(alvo)} criado: {quando:%d/%m/%Y às %H:%M}. O aviso sai neste canal."

    async def _criar_enquete(self, dados: dict) -> str:
        canal = self.mensagem.channel
        if not canal.permissions_for(self.mensagem.author).create_polls:
            return "Recusado: essa pessoa não pode criar enquetes neste canal."
        if not canal.permissions_for(self._servidor.me).create_polls:
            return "Recusado: me falta a permissão Criar enquetes neste canal."
        opcoes = list(dict.fromkeys(" ".join(opcao.split())[:55] for opcao in dados["opcoes"]))
        opcoes = [opcao for opcao in opcoes if opcao][:10]
        pergunta = " ".join(dados["pergunta"].split())[:300]
        if len(opcoes) < 2 or not pergunta:
            return "Recusado: preciso de uma pergunta e de pelo menos duas opções diferentes."
        horas = min(168, max(1, int(dados["horas"])))
        enquete = discord.Poll(pergunta, duration=timedelta(hours=horas), multiple=bool(dados["multipla"]))
        for opcao in opcoes:
            enquete.add_answer(text=opcao)
        await canal.send(poll=enquete)
        return "Enquete publicada no canal."

    async def _ver_servidor(self, dados: dict) -> str:
        servidor, assunto = self._servidor, dados["assunto"]
        if self.publico and assunto == "movimento":
            return "Recusado: esses números são só da gerência."
        if assunto == "geral":
            bots = sum(membro.bot for membro in servidor.members)
            return (
                f"{servidor.name}: {servidor.member_count} membros, sendo {bots} bots. Impulsos: "
                f"{servidor.premium_subscription_count} (nível {servidor.premium_tier}). "
                f"Criado em {servidor.created_at:%d/%m/%Y}. Dono: {servidor.owner or 'desconhecido'}."
            )
        if assunto == "canais":
            linhas = []
            for categoria, canais in servidor.by_category():
                visiveis = [c for c in canais if c.permissions_for(self.mensagem.author).view_channel]
                if visiveis:
                    nomes = ", ".join(f"{canal.name} <#{canal.id}>" for canal in visiveis)
                    linhas.append(f"{categoria.name if categoria else 'Sem categoria'}: {nomes}")
            return "\n".join(linhas)[:6000]
        if assunto == "cargos":
            cargos = [cargo for cargo in reversed(servidor.roles) if not cargo.is_default() and not cargo.managed]
            return "\n".join(f"{cargo.name}: {len(cargo.members)}" for cargo in cargos)[:5000] or "Nenhum cargo."
        if assunto == "boosters":
            boosters = sorted(servidor.premium_subscribers, key=lambda membro: membro.premium_since)
            linhas = [f"{nome_limpo(m)}, desde {m.premium_since:%d/%m/%Y}" for m in boosters]
            return "\n".join(linhas)[:5000] or "Ninguém está impulsionando agora."
        if assunto == "eventos":
            eventos = sorted(servidor.scheduled_events, key=lambda evento: evento.start_time)
            linhas = [f"{e.name}: {e.start_time.astimezone(FUSO):%d/%m/%Y às %H:%M}" for e in eventos]
            return "\n".join(linhas) or "Nenhum evento agendado no Discord."
        if assunto == "calls":
            linhas = [
                f"{canal.name}: " + ", ".join(nome_limpo(membro) for membro in canal.members if not membro.bot)
                for canal in servidor.voice_channels
                if any(not membro.bot for membro in canal.members) and canal.permissions_for(self.mensagem.author).view_channel
            ]
            return "\n".join(linhas) or "Ninguém em call agora."
        if assunto == "movimento":
            linhas = []
            for nome, dias in (("Últimas 24 horas", 1), ("Últimos 7 dias", 7), ("Últimos 30 dias", 30)):
                desde = datetime.fromtimestamp(time.time() - dias * DIA, FUSO)
                entradas, saidas = await self.database.event_counts(servidor.id, desde)
                linhas.append(f"{nome}: {entradas} entradas, {saidas} saídas")
            return "\n".join(linhas) + "\nO registro começou em 31/12/2026."
        if assunto == "membro":
            return self._ver_membro((dados.get("membro") or "").strip())
        return "Assunto desconhecido."

    def _ver_membro(self, busca: str) -> str:
        if not busca:
            return "Faltou dizer qual membro."
        membro = self._achar_pessoa(busca)
        if isinstance(membro, str):
            return membro
        entrou = f"{membro.joined_at.astimezone(FUSO):%d/%m/%Y}" if membro.joined_at else "data desconhecida"
        cargos = ", ".join(cargo.name for cargo in reversed(membro.roles) if not cargo.is_default()) or "nenhum"
        return (
            f"{nome_limpo(membro)} ({membro.name}, ID {membro.id}). Entrou em {entrou}. "
            f"Conta criada em {membro.created_at:%d/%m/%Y}. Cargos: {cargos}. "
            f"Booster: {'sim' if membro.premium_since else 'não'}."
        )

    async def _ler_canal(self, dados: dict) -> str:
        quantidade = min(100, max(10, int(dados["quantidade"])))
        linhas = []
        async for mensagem in self.mensagem.channel.history(limit=quantidade, before=self.mensagem):
            texto = texto_da_mensagem(mensagem)[:400]
            if texto:
                hora = f"{mensagem.created_at.astimezone(FUSO):%d/%m %H:%M}"
                linhas.append(f"[{hora}] {nome_limpo(mensagem.author)}: {texto}")
        return "\n".join(reversed(linhas))[-14000:] or "O canal está vazio."
