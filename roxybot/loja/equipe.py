"""Quem atende e quem administra a loja."""

import discord
from discord.ext import commands

from ..equipe import CHEFES

CARGO_CHEFE_VENDAS_ID = 1588300683617116251
CARGO_VENDEDOR_ID = 1588300619247132812

# Descontos prometidos em !painel-vantagens. Aparecem no pedido para o vendedor aplicar quando couber.
VANTAGENS = (
    (1588242034471469168, 50, "Contribuidor Premium: **50%** na criação de cargos, famílias e calls privadas"),
    (1564125832350408795, 25, "Booster: **25%** na compra de cargos"),
)


def e_gestor(pessoa: discord.Member) -> bool:
    """Cupons, produtos e relatório: só Sants, Queiroz e o Chefe de Vendas. Nem administrador entra."""
    return pessoa.id in CHEFES or pessoa.get_role(CARGO_CHEFE_VENDAS_ID) is not None


def e_vendedor(pessoa: discord.Member) -> bool:
    return e_gestor(pessoa) or pessoa.get_role(CARGO_VENDEDOR_ID) is not None or pessoa.guild_permissions.administrator


def vantagem_de(pessoa: discord.Member | None) -> str:
    return next((texto for cargo, _, texto in VANTAGENS if pessoa and pessoa.get_role(cargo)), "")


def percentual_de(pessoa: discord.Member | None) -> int:
    """O maior desconto de apoiador que um vendedor pode dar sozinho."""
    return max((desconto for cargo, desconto, _ in VANTAGENS if pessoa and pessoa.get_role(cargo)), default=0)


def aberto_a_membros(canal: discord.TextChannel | discord.Thread, cliente_id: int = 0) -> bool:
    """Se os membros (ou este cliente) veem o canal. Lá não pode sair nada interno."""
    if canal.permissions_for(canal.guild.default_role).view_channel:
        return True
    cliente = canal.guild.get_member(cliente_id)
    return cliente is not None and not e_vendedor(cliente) and canal.permissions_for(cliente).view_channel


def exigir_gestor(ctx: commands.Context) -> bool:
    if ctx.guild is None:
        raise commands.NoPrivateMessage
    if not e_gestor(ctx.author):
        raise commands.CheckFailure(f"Isso é só com o **Sants**, o **Queiroz** ou <@&{CARGO_CHEFE_VENDAS_ID}>.")
    return True


def exigir_painel(ctx: commands.Context) -> bool:
    if ctx.guild is None:
        raise commands.NoPrivateMessage
    if not (e_gestor(ctx.author) or ctx.author.guild_permissions.manage_guild):
        raise commands.MissingPermissions(["manage_guild"])
    return True
