"""O que a Roxy sabe do Connect Club. Vai junto com a personalidade, na parte que fica em cache."""

import re

import discord

from ..cogs import boasvindas, notificarbooster, presenca, saida, vantagensbooster
from ..equipe import (
    CANAL_LOJA_ID,
    CANAL_PARCEIROS_ID,
    CANAL_PARCERIAS_INFO_ID,
    CANAL_PARCERIAS_PEDIR_ID,
    CANAL_PARCERIAS_SOLICITACOES_ID,
    CANAL_PARCERIAS_TEXTOS_ID,
)

MAX_EMOJIS = 30
MAX_FIGURINHAS = 15
# "emoji_1432" não diz nada a ela.
SEM_NOME = re.compile(r"emoji_?\d+|\d+", re.IGNORECASE)


def montar(
    servidor: discord.Guild, ensinamentos: list[tuple[int, str]], *, publico: bool = False, vantagens: dict[str, str] | None = None
) -> str:
    """Fatos garantidos pelo código, emojis do servidor e o que os chefes ensinaram."""
    parcerias = (
        f"- Parcerias: informações em <#{CANAL_PARCERIAS_INFO_ID}> e pedidos em <#{CANAL_PARCERIAS_PEDIR_ID}>. "
        f"Os parceiros aparecem em <#{CANAL_PARCEIROS_ID}>.\n"
    )
    if not publico:
        parcerias += (
            f"- Parcerias, por dentro: a equipe decide as solicitações em <#{CANAL_PARCERIAS_SOLICITACOES_ID}> e libera os "
            f"textos em <#{CANAL_PARCERIAS_TEXTOS_ID}>.\n"
        )
    partes = [
        "# O QUE VOCÊ SABE DO CONNECT CLUB\n"
        "- Escreva canais como <#ID>, para virarem links.\n"
        f"- Boas-vindas: <#{boasvindas.CANAL_ID}>. Você recebe quem chega. Despedidas: <#{saida.CANAL_ID}>.\n"
        # Acompanha os destaques das boas-vindas, sem depender do nome de cada um.
        + "".join(f"- {nome}: <#{canal}>.\n" for canal, _, nome, _ in boasvindas.DESTAQUES)
        + f"- Loja (Storeclub): <#{CANAL_LOJA_ID}>. Compras e cupons pelos botões de lá; quem atende é a equipe de vendas.\n"
        f"- Mural de impulsos: <#{notificarbooster.CANAL_IMPULSOS_ID}>. Você agradece cada novo booster.\n"
        f"- Vantagens de booster: <#{vantagensbooster.CANAL_BENEFICIOS_ID}>.\n"
        + parcerias
        + f"- Você fica 24 horas na call <#{presenca.CANAL_VOZ_ID}>, sem ouvir nem falar.\n"
        "- Seus comandos estão em `!ajuda-roxy`. Os de configuração pedem Gerenciar Servidor.",
        "# VANTAGENS DE APOIADOR (iguais às do painel)\n" + _vantagens(vantagens),
    ]
    if ensinamentos:
        partes.append(
            "# O QUE SANTS E QUEIROZ TE ENSINARAM\n"
            "Informação oficial. Se conflitar com outra coisa, isto vale.\n"
            + "\n".join(f"- {texto}" if publico else f"#{id_} {texto}" for id_, texto in ensinamentos)
        )
    elif publico:
        partes.append(
            "# REGRAS E DETALHES DO SERVIDOR\nVocê só sabe o que está acima. Perguntaram outra coisa? Diga que não sabe e indique a equipe."
        )
    else:
        partes.append(
            "# REGRAS E DETALHES DO SERVIDOR\n"
            "Ninguém te ensinou ainda. Se perguntarem, diga que não sabe e peça ao Sants ou ao Queiroz para te ensinar."
        )
    # Só o nome: utils/texto.py troca pelo código, que gastaria cinco vezes mais.
    emojis = [f":{emoji.name}:" for emoji in servidor.emojis if emoji.available and not SEM_NOME.fullmatch(emoji.name)]
    if emojis:
        partes.append("# EMOJIS DO SERVIDOR\n" + " ".join(emojis[:MAX_EMOJIS]))
    figurinhas = [figurinha.name for figurinha in servidor.stickers if figurinha.available][:MAX_FIGURINHAS]
    if figurinhas:
        partes.append("# FIGURINHAS DO SERVIDOR\n" + ", ".join(figurinhas))
    return "\n\n".join(partes)


def _vantagens(editados: dict[str, str] | None) -> str:
    """Lê o próprio painel: mudou lá, ou com !editar, ela já sabe."""
    painel = vantagensbooster.criar_painel_vantagens(None, editados)
    textos = [item.content for item in painel.walk_children() if isinstance(item, discord.ui.TextDisplay)]
    linhas = re.sub(r"<a?:\w+:\d+>", "-", "\n".join(textos[1:])).splitlines()
    return "\n".join(linha.strip() for linha in linhas)
