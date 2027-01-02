"""Leitura e divisão de textos do Discord."""

import re

import discord

# Um pouco abaixo dos 4.000 caracteres que uma mensagem em Componentes V2 aceita.
LIMITE_MENSAGEM = 3800


def nome_limpo(pessoa: discord.abc.User) -> str:
    """Nome exibido, sem caracteres que confundam a conversa enviada à IA."""
    nome = " ".join(re.sub(r"[<>\[\]:`\n]", "", pessoa.display_name).split())
    return nome[:40] or "alguém"


def texto_da_mensagem(mensagem: discord.Message) -> str:
    """O texto de uma mensagem comum, com embed ou feita com Componentes V2."""
    partes = [mensagem.clean_content] if mensagem.content else []

    def visitar(componente) -> None:
        if isinstance(componente, discord.TextDisplay):
            partes.append(componente.content)
        for filho in getattr(componente, "children", ()):
            visitar(filho)

    for embed in (embed for embed in mensagem.embeds if embed.type == "rich"):
        partes += [texto for texto in (embed.title, embed.description) if texto]
        partes += [f"{campo.name}: {campo.value}" for campo in embed.fields]
    for componente in mensagem.components:
        visitar(componente)
    if mensagem.poll is not None:
        opcoes = "; ".join(f"{opcao.text} ({opcao.vote_count} votos)" for opcao in mensagem.poll.answers)
        partes.append(f"Enquete: {mensagem.poll.question} Opções: {opcoes}")
    return "\n".join(partes).strip()


def dividir(texto: str, limite: int = LIMITE_MENSAGEM) -> list[str]:
    """Quebra em partes, de preferência entre linhas, sem deixar bloco de código aberto."""
    partes: list[str] = []
    atual, bloco = "", ""
    for linha in texto.split("\n"):
        pedacos = [linha[i : i + limite - 50] for i in range(0, len(linha), limite - 50)] or [""]
        for pedaco in pedacos:
            if atual and len(atual) + len(pedaco) + 5 > limite:
                partes.append(atual.rstrip("\n") + ("\n```" if bloco else ""))
                atual = f"{bloco}\n" if bloco else ""
            atual += pedaco + "\n"
        if linha.lstrip().startswith("```"):
            bloco = "" if bloco else linha.strip()[:30]
    partes.append(atual.rstrip("\n"))
    return [parte for parte in partes if parte.strip()]


EMOJI = re.compile(r"<a?:(\w+):\d+>")
CODIGO = re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)


def emojis_por_nome(texto: str) -> str:
    """<a:nome:123> vira :nome:, bem mais barato de mandar para a IA."""
    return EMOJI.sub(r":\1:", texto)


def emojis_de_verdade(servidor: discord.Guild, texto: str) -> str:
    """O caminho de volta, sem mexer em código. Nome que não existe no servidor fica como está."""
    emojis = {emoji.name: str(emoji) for emoji in servidor.emojis if emoji.available}
    partes = CODIGO.split(texto)
    for posicao in range(0, len(partes), 2):
        partes[posicao] = re.sub(
            r"(?<![<\w]):(\w{2,32}):(?!\d)", lambda achado: emojis.get(achado[1], achado[0]), partes[posicao]
        )
    return "".join(partes)
