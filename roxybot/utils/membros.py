"""Acha membros e cargos pelo jeito que as pessoas falam deles."""

import re
import unicodedata
from difflib import SequenceMatcher

import discord


def simplificar(nome: str) -> str:
    """Tira acentos, enfeites e letras estilizadas: "✦ 𝓑𝓲𝓪 ✦" vira "bia"."""
    simples = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().casefold()
    return " ".join(re.findall(r"[a-z0-9]+", simples))


def achar_membros(servidor: discord.Guild, busca: str) -> list[discord.Member]:
    """Aceita menção, ID ou nome. Devolve vários só quando o nome serve igualmente para mais de um."""
    numero = busca.strip("<@!> ")
    if numero.isdigit() and len(numero) > 15:
        membro = servidor.get_member(int(numero))
        return [membro] if membro else []
    alvo = simplificar(busca)
    if not alvo:
        # Nome feito só de símbolos: compara como está.
        return [m for m in servidor.members if m.display_name == busca.strip().lstrip("@")]
    notas: dict[discord.Member, float] = {}
    for membro in servidor.members:
        nomes = {simplificar(nome) for nome in (membro.name, membro.display_name, membro.global_name or "")} - {""}
        notas[membro] = max((_semelhanca(alvo, nome) for nome in nomes), default=0)
    melhor = max(notas.values(), default=0)
    if melhor < 0.75:
        return []
    return [membro for membro, nota in notas.items() if nota == melhor]


def _semelhanca(alvo: str, nome: str) -> float:
    if alvo == nome:
        return 1.0
    if alvo in nome.split():
        return 0.95
    if len(alvo) >= 3 and nome.startswith(alvo):
        return 0.9
    if len(alvo) >= 4 and alvo in nome:
        return 0.85
    # Erro de digitação: "queiros" em vez de "queiroz".
    nota = SequenceMatcher(None, alvo, nome).ratio()
    return nota * 0.9 if len(alvo) >= 4 and nota >= 0.84 else 0.0


def achar_cargo(servidor: discord.Guild, busca: str) -> discord.Role | None:
    numero = busca.strip("<@&> ")
    if numero.isdigit() and len(numero) > 15:
        return servidor.get_role(int(numero))
    alvo = simplificar(busca)
    cargos = [cargo for cargo in servidor.roles if not cargo.is_default()]
    iguais = [cargo for cargo in cargos if simplificar(cargo.name) == alvo]
    parecidos = iguais or [cargo for cargo in cargos if len(alvo) >= 4 and alvo in simplificar(cargo.name)]
    return parecidos[0] if len(parecidos) == 1 else None
