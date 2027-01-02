"""Mensagens que dá para editar pelo Discord, com !editar.

O texto original mora no topo do arquivo de cada mensagem. O que alguém muda pelo Discord
fica no banco e tem prioridade, até a pessoa voltar ao original.
"""

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import discord
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .models import TextoEditado
from .utils.texto import EMOJI, emojis_de_verdade

log = logging.getLogger(__name__)

MARCADOR = re.compile(r"\{(\w+)\}")
CANAL = re.compile(r"<#(\d+)>")
NOME_DE_CANAL = re.compile(r"(?<![\w<&#])#([^\s<>#*`.,;:!?()]+)")
# Quem digita só isto esconde a parte.
ESCONDER = "-"
# Uma mensagem aceita 4.000 caracteres. Sobra espaço para nomes longos no lugar dos marcadores.
MAXIMO = 3600


@dataclass(frozen=True)
class Campo:
    nome: str
    padrao: str
    dica: str = ""
    curto: bool = False
    obrigatorio: bool = False
    maximo: int = 1500


@dataclass(frozen=True)
class Mensagem:
    """Uma mensagem da Roxy, com até 5 campos: é o que cabe em um formulário do Discord."""

    chave: str
    nome: str
    icone: str
    descricao: str
    campos: dict[str, Campo]
    # Nomes entre chaves que a Roxy troca na hora, como {user}.
    marcadores: tuple[str, ...] = ()
    # Recebe os textos prontos e levanta ValueError se algo não pode ficar assim.
    validar: Callable[[dict[str, str]], None] | None = field(default=None, compare=False)

    @property
    def originais(self) -> dict[str, str]:
        return {chave: campo.padrao for chave, campo in self.campos.items()}


@dataclass(frozen=True)
class Editavel:
    """O que o editor precisa de cada módulo: como mostrar a prévia e como pôr no ar."""

    mensagem: Mensagem
    previa: Callable[[discord.Member, dict[str, str]], discord.ui.LayoutView]
    publicar: Callable[[discord.Guild], Awaitable[str]]


class Textos:
    """Cópia em memória do que foi editado, para montar qualquer mensagem sem consultar o banco."""

    def __init__(self, sessions: async_sessionmaker) -> None:
        self.sessions = sessions
        self._editados: dict[tuple[int, str], dict[str, str]] = {}

    async def carregar(self) -> None:
        self._editados = {}
        async with self.sessions() as sessao:
            for linha in await sessao.scalars(select(TextoEditado)):
                self._editados.setdefault((linha.guild_id, linha.mensagem), {})[linha.campo] = linha.texto

    def de(self, servidor: int, mensagem: Mensagem) -> dict[str, str]:
        """Os textos que valem agora. Uma parte escondida vem vazia."""
        return completar(mensagem, self._editados.get((servidor, mensagem.chave), {}))

    def foi_editada(self, servidor: int, mensagem: Mensagem) -> bool:
        return bool(self._editados.get((servidor, mensagem.chave)))

    async def salvar(self, servidor: int, mensagem: Mensagem, valores: dict[str, str]) -> None:
        """Troca tudo o que estava salvo. Campo vazio ou igual ao original não ocupa o banco."""
        valores = {
            chave: valor for chave, valor in valores.items() if valor and valor != mensagem.campos[chave].padrao
        }
        async with self.sessions.begin() as sessao:
            await sessao.execute(
                delete(TextoEditado).where(TextoEditado.guild_id == servidor, TextoEditado.mensagem == mensagem.chave)
            )
            for campo, texto in valores.items():
                sessao.add(TextoEditado(guild_id=servidor, mensagem=mensagem.chave, campo=campo, texto=texto))
        self._editados[servidor, mensagem.chave] = valores


def completar(mensagem: Mensagem, valores: dict[str, str]) -> dict[str, str]:
    textos = {chave: valores.get(chave) or campo.padrao for chave, campo in mensagem.campos.items()}
    return {chave: "" if texto == ESCONDER else texto for chave, texto in textos.items()}


def conferir(mensagem: Mensagem, valores: dict[str, str]) -> None:
    """Levanta ValueError com uma frase que a pessoa consegue resolver."""
    for chave, campo in mensagem.campos.items():
        if valores.get(chave) == ESCONDER and campo.obrigatorio:
            raise ValueError(f"**{campo.nome}** não pode ficar escondido.")
    textos = completar(mensagem, valores)
    for chave, texto in textos.items():
        for nome in MARCADOR.findall(texto):
            if nome not in mensagem.marcadores:
                aceitos = ", ".join(f"`{{{m}}}`" for m in mensagem.marcadores) or "nenhum"
                raise ValueError(
                    f"Não conheço `{{{nome}}}` em **{mensagem.campos[chave].nome}**. Nesta mensagem dá para usar: {aceitos}."
                )
    if sum(map(len, textos.values())) > MAXIMO:
        raise ValueError(f"A mensagem passou de {MAXIMO} caracteres. Encurte um pouco.")
    if mensagem.validar is not None:
        mensagem.validar(textos)


def para_editar(servidor: discord.Guild, texto: str) -> str:
    """Troca os códigos por nomes: `:emoji:` e `#canal` são mais fáceis de ler e escrever."""
    emojis = {str(emoji) for emoji in servidor.emojis if emoji.available}
    simples = EMOJI.sub(lambda achado: f":{achado[1]}:" if achado[0] in emojis else achado[0], texto)

    def nomear(achado: re.Match) -> str:
        canal = servidor.get_channel(int(achado[1]))
        return f"#{canal.name}" if canal is not None else achado[0]

    simples = CANAL.sub(nomear, simples)
    # Dois canais com o mesmo nome, por exemplo: se a volta não for idêntica, fica o código.
    return simples if de_editar(servidor, simples) == texto else texto


def de_editar(servidor: discord.Guild, texto: str) -> str:
    canais = {canal.name: canal.mention for canal in reversed(servidor.channels)}
    texto = NOME_DE_CANAL.sub(lambda achado: canais.get(achado[1], achado[0]), texto)
    return emojis_de_verdade(servidor, texto)
