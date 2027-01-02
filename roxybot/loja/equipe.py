"""Quem atende e quem administra a loja."""

import discord

from ..equipe import CHEFES

CARGO_CHEFE_VENDAS_ID = 1588300683617116251
CARGO_VENDEDOR_ID = 1588300619247132812

# Descontos prometidos em !painel-vantagens. Aparecem no pedido para o vendedor aplicar quando couber.
VANTAGENS = (
    (1588242034471469168, "Contribuidor Premium: **50%** na criação de cargos, famílias e calls privadas"),
    (1564125832350408795, "Booster: **25%** na compra de cargos"),
)


def e_gestor(pessoa: discord.Member) -> bool:
    """Cupons, produtos e relatório: só Sants, Queiroz e o Chefe de Vendas. Nem administrador entra."""
    return pessoa.id in CHEFES or pessoa.get_role(CARGO_CHEFE_VENDAS_ID) is not None


def e_vendedor(pessoa: discord.Member) -> bool:
    return e_gestor(pessoa) or pessoa.get_role(CARGO_VENDEDOR_ID) is not None or pessoa.guild_permissions.administrator


def vantagem_de(pessoa: discord.Member) -> str:
    return next((texto for cargo, texto in VANTAGENS if pessoa.get_role(cargo)), "")
