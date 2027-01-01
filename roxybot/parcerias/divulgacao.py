"""Divulgação do parceiro: lê o texto e o banner do ticket, confere tudo e guarda cada versão."""

import re
import time
from dataclasses import dataclass, field

import discord
from sqlalchemy import select, update

from ..database import Database
from ..models import Divulgacao, Parceria
from ..moderacao.deteccao import CONVITE, link_de_golpe
from .atendente import Atendente
from .convites import verificar
from .propostas import dados_de

# Situações. Só uma versão em CONFERIR pode ser liberada pela equipe.
PUBLICANDO, CONFERIR, PUBLICADA, DEVOLVIDA = "publicando", "conferir", "publicada", "devolvida"

MIN_TEXTO = 30
# Sobra espaço para o título dentro dos 4.000 caracteres do Discord.
MAX_TEXTO = 3000
MAX_CONVITES = 3
MAX_ARQUIVO = 20_000
IMAGENS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}

BLOCO = re.compile(r"```(?:[a-z]+\n)?(.+?)```", re.DOTALL | re.IGNORECASE)
MARCACAO_GERAL = re.compile(r"(?:\|\|\s*)?(?:@(?:everyone|here)|<@&\d+>)(?:\s*\|\|)?")
EMOJI = re.compile(r"<a?:\w+:(\d+)>")


@dataclass(slots=True)
class Conferencia:
    texto: str = ""
    link: str = ""
    banner: discord.Attachment | None = None
    # Algo que a própria pessoa resolve, como um convite vencido.
    pedir: str = ""
    # O que a equipe precisa olhar com atenção antes de publicar.
    alertas: list[str] = field(default_factory=list)


def imagem_de(mensagem: discord.Message) -> discord.Attachment | None:
    return next((anexo for anexo in mensagem.attachments if _tipo(anexo) in IMAGENS), None)


def nome_do_banner(anexo: discord.Attachment) -> str:
    return f"banner.{IMAGENS.get(_tipo(anexo), 'png')}"


def _tipo(anexo: discord.Attachment) -> str:
    return (anexo.content_type or "").split(";")[0]


async def texto_dos_arquivos(mensagem: discord.Message) -> str:
    """Textos longos viram message.txt no Discord."""
    textos = []
    for anexo in mensagem.attachments:
        if anexo.filename.lower().endswith((".txt", ".md")) and anexo.size <= MAX_ARQUIVO:
            try:
                textos.append((await anexo.read()).decode("utf-8", "replace"))
            except discord.HTTPException:
                continue
    return "\n".join(textos)


def parece_material(mensagem: discord.Message) -> bool:
    """Texto de divulgação ou banner, mesmo sem chamar a Roxy pelo nome."""
    return bool(mensagem.attachments or len(mensagem.content) >= 150 or CONVITE.search(mensagem.content))


def limpar(cliente: discord.Client, texto: str, comeca: str = "", termina: str = "") -> str:
    """Mantém o texto do parceiro como ele escreveu, sem o que não funciona ou não deve ir ao canal."""
    # Muita gente manda o texto em bloco de código, para copiar com a formatação.
    blocos = [bloco for bloco in BLOCO.findall(texto) if len(bloco.strip()) >= MIN_TEXTO]
    if blocos:
        texto = "\n".join(blocos)
    if comeca and (inicio := texto.find(comeca)) > 0:
        texto = texto[inicio:]
    if termina and (fim := texto.rfind(termina)) >= 0:
        texto = texto[: fim + len(termina)]
    texto = MARCACAO_GERAL.sub("", texto)
    # Emoji de um servidor em que a Roxy não está viraria só :nome:.
    texto = EMOJI.sub(lambda achado: achado[0] if cliente.get_emoji(int(achado[1])) else "", texto)
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


async def conferir(
    cliente: discord.Client, servidor: discord.Guild, atendente: Atendente, parceria: Parceria,
    mensagens: list[discord.Message], banner: discord.Attachment | None, comeca: str, termina: str,
) -> Conferencia:
    partes = []
    for mensagem in mensagens:
        partes += [mensagem.content, await texto_dos_arquivos(mensagem)]
    resultado = Conferencia(limpar(cliente, "\n".join(filter(None, partes)), comeca, termina), banner=banner)
    dados = dados_de(parceria)
    if len(resultado.texto) < MIN_TEXTO:
        resultado.pedir = "não há texto de divulgação nessas mensagens; peça o texto completo"
    elif len(resultado.texto) > MAX_TEXTO:
        resultado.pedir = f"o texto tem {len(resultado.texto)} caracteres; peça uma versão com até {MAX_TEXTO}"
    elif banner is not None and banner.size > servidor.filesize_limit:
        resultado.pedir = f"o banner é pesado demais; peça um com até {servidor.filesize_limit // 1024**2} MB"
    if resultado.pedir:
        return resultado

    if golpe := link_de_golpe(resultado.texto):
        resultado.alertas.append(f"Link perigoso: {golpe}.")
    codigos = list(dict.fromkeys(CONVITE.findall(resultado.texto)))
    if len(codigos) > MAX_CONVITES:
        resultado.alertas.append(f"O texto tem {len(codigos)} convites.")
    for codigo in codigos[:MAX_CONVITES] or CONVITE.findall(dados["link"])[:1]:
        convite = await verificar(cliente, servidor, f"https://discord.gg/{codigo}", "")
        if convite.pedir:
            resultado.pedir = convite.pedir
            return resultado
        if convite.servidor is None:
            resultado.alertas.append(f"Não consegui conferir o convite `{codigo}`.")
        elif convite.servidor != parceria.convite_servidor:
            resultado.alertas.append(f"O convite `{codigo}` não é do servidor que vocês aprovaram.")
        resultado.link = resultado.link or f"https://discord.gg/{codigo}"
    if not resultado.link and re.fullmatch(r"https?://\S{4,400}", dados["link"]) and not link_de_golpe(dados["link"]):
        resultado.link = dados["link"]
    resultado.alertas += await atendente.revisar(
        servidor.id, dados["comunidade"], resultado.texto, banner.url if banner is not None else None
    )
    return resultado


class Divulgacoes:
    """Cada texto recebido é uma versão. A equipe libera exatamente a que viu."""

    def __init__(self, database: Database) -> None:
        self.sessions = database.sessions

    async def guardar(self, parceria: int, conferencia: Conferencia, mensagem_banner: int | None) -> Divulgacao:
        divulgacao = Divulgacao(
            parceria_id=parceria, texto=conferencia.texto, link=conferencia.link,
            banner_mensagem=mensagem_banner if conferencia.banner else None,
            banner_anexo=conferencia.banner.id if conferencia.banner else None,
            situacao=CONFERIR, criado_em=int(time.time()),
        )
        async with self.sessions() as sessao:
            await sessao.execute(
                update(Divulgacao)
                .where(Divulgacao.parceria_id == parceria, Divulgacao.situacao == CONFERIR)
                .values(situacao=DEVOLVIDA)
            )
            sessao.add(divulgacao)
            await sessao.commit()
        return divulgacao

    async def localizar(self, id_: int, canal: int, mensagem: int) -> None:
        """Onde está a prévia, para poder atualizá-la depois."""
        async with self.sessions() as sessao:
            await sessao.execute(
                update(Divulgacao).where(Divulgacao.id == id_).values(canal_id=canal, mensagem_id=mensagem)
            )
            await sessao.commit()

    async def buscar(self, id_: int) -> Divulgacao | None:
        async with self.sessions() as sessao:
            return await sessao.get(Divulgacao, id_)

    async def atual(self, parceria: int) -> Divulgacao | None:
        """A versão mais nova que ainda vale."""
        async with self.sessions() as sessao:
            return await sessao.scalar(
                select(Divulgacao)
                .where(Divulgacao.parceria_id == parceria, Divulgacao.situacao.in_((CONFERIR, PUBLICADA)))
                .order_by(Divulgacao.id.desc())
                .limit(1)
            )

    async def mudar(self, id_: int, de: str, **valores) -> bool:
        """Muda a situação uma vez só, mesmo com dois cliques."""
        async with self.sessions() as sessao:
            resultado = await sessao.execute(
                update(Divulgacao).where(Divulgacao.id == id_, Divulgacao.situacao == de).values(**valores)
            )
            await sessao.commit()
            return resultado.rowcount == 1
