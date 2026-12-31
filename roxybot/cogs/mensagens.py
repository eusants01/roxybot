import logging
from pathlib import Path

import discord

log = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FormatoSeguro(dict[str, str]):
    """Mantém visível qualquer placeholder desconhecido, sem quebrar a mensagem."""

    def __missing__(self, chave: str) -> str:
        return "{" + chave + "}"


def formatar_mensagem(modelo: str, membro: discord.Member) -> str:
    valores = FormatoSeguro(
        user=membro.mention,
        user_name=discord.utils.escape_markdown(membro.display_name),
        server=discord.utils.escape_markdown(membro.guild.name),
        member_count=str(membro.guild.member_count or 0),
    )
    return modelo.format_map(valores)


async def enviar_mensagem_com_banner(
    bot: discord.Client,
    membro: discord.Member,
    *,
    canal_id: int | None,
    modelo: str,
    tipo: str,
    banner: Path,
    titulo: str,
    rodape: str,
) -> bool:
    if canal_id is None:
        log.info("Canal de %s ainda não foi configurado no servidor %s", tipo, membro.guild.id)
        return False

    canal = membro.guild.get_channel(canal_id)
    if canal is None:
        try:
            canal = await membro.guild.fetch_channel(canal_id)
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            log.exception("Não foi possível acessar o canal configurado (%s)", canal_id)
            return False

    if not isinstance(canal, (discord.TextChannel, discord.Thread)):
        log.error("O canal configurado para %s não aceita mensagens de texto", tipo)
        return False

    embed = discord.Embed(
        title=titulo,
        description=formatar_mensagem(modelo, membro),
        color=discord.Color.from_str("#B84BFF"),
    )
    embed.set_thumbnail(url=membro.display_avatar.url)
    embed.set_footer(text=rodape)
    if bot.user is not None:
        embed.set_author(name="CONNECT CLUB • ROXY", icon_url=bot.user.display_avatar.url)

    autorizadas = discord.AllowedMentions(
        users=[membro] if tipo == "boas-vindas" else False,
        roles=False,
        everyone=False,
    )
    try:
        if banner.is_file():
            nome_arquivo = "roxy-boasvindas.png" if tipo == "boas-vindas" else "roxy-saida.png"
            embed.set_image(url=f"attachment://{nome_arquivo}")
            await canal.send(
                embed=embed,
                file=discord.File(banner, filename=nome_arquivo),
                allowed_mentions=autorizadas,
            )
        else:
            log.error("Banner não encontrado: %s", banner)
            await canal.send(embed=embed, allowed_mentions=autorizadas)
    except (discord.Forbidden, discord.HTTPException):
        log.exception("Falha ao enviar mensagem de %s para o canal %s", tipo, canal_id)
        return False
    return True
