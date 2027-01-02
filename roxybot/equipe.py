"""Quem manda na Roxy e onde a gerência conversa."""

from discord.ext import commands

CANAL_GERENCIA_ID = 1569747324840841436
CANAL_SUPORTE_ID = 1588738566945513575
CANAL_PARCERIAS_INFO_ID = 1588003687245025382
CANAL_PARCERIAS_PEDIR_ID = 1588004311349207134
CANAL_PARCEIROS_ID = 1588004802003083364
# Internos: as solicitações de parceria e os textos que esperam a equipe publicar.
CANAL_PARCERIAS_SOLICITACOES_ID = 1588453817316278304
CANAL_PARCERIAS_TEXTOS_ID = 1588454337859026974

# Storeclub. Os cargos da equipe de vendas ficam em loja/equipe.py.
CANAL_LOJA_ID = 1588296527086878912
CATEGORIA_LOJA_ID = 1588296145371791420
CANAL_PROMOCOES_ID = 1588313446166953984
CANAL_AVALIACOES_ID = 1588313371500085359
CANAL_VENDAS_ID = 1588718524753379561
CANAL_COMPROVANTES_ID = 1588765538128236665

CRIADOR_ID = 925863471902503033  # Sants
DONO_ID = 785931144943632424  # Queiroz
CHEFES = {
    CRIADOR_ID: "Sants, o seu criador",
    DONO_ID: "Queiroz, o dono do servidor",
}


def exigir_chefe(ctx: commands.Context) -> bool:
    if ctx.author.id not in CHEFES:
        raise commands.CheckFailure("Isso é só com o **Sants** ou o **Queiroz**.")
    return True


def exigir_gerencia(ctx: commands.Context) -> bool:
    """Comandos com informação interna só respondem no canal da gerência."""
    if ctx.guild is None:
        raise commands.NoPrivateMessage
    if ctx.channel.id != CANAL_GERENCIA_ID:
        raise commands.CheckFailure(f"Esse comando só funciona em <#{CANAL_GERENCIA_ID}>.")
    return True
