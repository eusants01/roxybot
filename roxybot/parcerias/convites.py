"""Confere o link da proposta direto no Discord, em vez de confiar no que foi digitado."""

import re
from dataclasses import dataclass, field
from datetime import timedelta

import discord

from ..moderacao.deteccao import CONVITE, link_de_golpe

SERVIDOR_NOVO = timedelta(days=30)


@dataclass(slots=True)
class Verificacao:
    fatos: list[str] = field(default_factory=list)
    alertas: list[str] = field(default_factory=list)
    servidor: int | None = None
    # O que a Roxy pode pedir ao solicitante. Os alertas são só da equipe.
    pedir: str = ""

    def texto(self) -> str:
        return "\n".join([*(f"✅ {fato}" for fato in self.fatos), *(f"⚠️ {alerta}" for alerta in self.alertas)])


def numero(porte: str) -> int | None:
    """ "cerca de 1,2 mil membros" vira 1200."""
    achado = re.search(r"(\d+(?:[.,]\d+)*)\s*(k|mil\b)?", porte.lower())
    if achado is None:
        return None
    bruto, milhar = achado.groups()
    if milhar:
        return int(float(bruto.replace(",", ".")) * 1000) if bruto.count(".") + bruto.count(",") <= 1 else None
    return int(re.sub(r"\D", "", bruto))


async def verificar(cliente: discord.Client, servidor: discord.Guild, link: str, porte: str) -> Verificacao:
    resultado = Verificacao()
    if golpe := link_de_golpe(link):
        resultado.alertas.append(f"Link perigoso: {golpe}. Não abram.")
        resultado.pedir = "o link enviado não parece seguro; peça o convite oficial do servidor"
        return resultado
    codigo = CONVITE.search(link)
    if codigo is None:
        resultado.alertas.append("Não é um convite do Discord, então não consigo conferir os números.")
        resultado.pedir = "se a comunidade tiver servidor no Discord, peça um convite permanente"
        return resultado
    try:
        convite = await cliente.fetch_invite(codigo[1], with_counts=True)
    except discord.NotFound:
        resultado.alertas.append("O convite não funciona: expirou ou foi digitado errado.")
        resultado.pedir = "o convite enviado não funciona; peça outro, permanente"
        return resultado
    except discord.HTTPException:
        resultado.alertas.append("O Discord não respondeu na hora de conferir o convite.")
        return resultado
    if convite.guild is None:
        resultado.alertas.append("O convite é de um grupo ou perfil, não de um servidor.")
        resultado.pedir = "o convite não é de um servidor; peça o convite do servidor"
        return resultado
    if convite.guild.id == servidor.id:
        resultado.alertas.append("O convite é do próprio Connect Club.")
        resultado.pedir = "o convite enviado é do próprio Connect Club; peça o da comunidade da pessoa"
        return resultado

    resultado.servidor = convite.guild.id
    membros, online = convite.approximate_member_count or 0, convite.approximate_presence_count or 0
    criado = discord.utils.snowflake_time(convite.guild.id)
    resultado.fatos.append(f"Convite válido para **{discord.utils.escape_markdown(convite.guild.name)}**")
    resultado.fatos.append(f"{membros} membros, {online} online agora")
    resultado.fatos.append(f"Servidor criado em {criado:%d/%m/%Y}")
    if discord.utils.utcnow() - criado < SERVIDOR_NOVO:
        resultado.alertas.append("O servidor tem menos de 30 dias.")
    if convite.expires_at is not None:
        resultado.alertas.append(f"O convite expira <t:{int(convite.expires_at.timestamp())}:R>.")
        resultado.pedir = "o convite é temporário; peça um que não expire"
    informado = numero(porte)
    if informado and membros and informado > membros * 1.5 and informado - membros > 50:
        resultado.alertas.append(f"Foram informados {informado} membros, mas o convite mostra {membros}.")
    return resultado
