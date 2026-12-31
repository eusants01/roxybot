import logging
from pathlib import Path

import discord
from discord.ext import commands

from ..database import Database

log = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BANNER_PATHS = {
    "join": PROJECT_ROOT / "assets" / "banners" / "welcome.png",
    "leave": PROJECT_ROOT / "assets" / "banners" / "goodbye.png",
}


class SafeFormat(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class Greetings(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self.database.record_event(
            guild_id=member.guild.id,
            member_id=member.id,
            event_type="join",
            display_name=member.display_name,
        )
        await self.send_event(member, "join")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self.database.record_event(
            guild_id=member.guild.id,
            member_id=member.id,
            event_type="leave",
            display_name=member.display_name,
        )
        await self.send_event(member, "leave")

    async def send_event(self, member: discord.Member, event_type: str) -> bool:
        settings = await self.database.get_settings(member.guild.id)
        channel_id = (
            settings.welcome_channel_id if event_type == "join" else settings.leave_channel_id
        )
        if channel_id is None:
            log.info("Canal de %s ainda não configurado para o servidor %s", event_type, member.guild.id)
            return False

        channel = member.guild.get_channel(channel_id)
        if channel is None:
            try:
                channel = await member.guild.fetch_channel(channel_id)
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                log.exception("Não consegui acessar o canal configurado (%s)", channel_id)
                return False

        template = settings.welcome_template if event_type == "join" else settings.leave_template
        values = SafeFormat(
            user=member.mention,
            user_name=discord.utils.escape_markdown(member.display_name),
            server=discord.utils.escape_markdown(member.guild.name),
            member_count=str(member.guild.member_count or 0),
        )
        description = template.format_map(values)
        is_join = event_type == "join"
        embed = discord.Embed(
            title="NOVA CONEXÃO DETECTADA" if is_join else "UMA CONEXÃO SE DESPEDIU",
            description=description,
            color=discord.Color.from_str("#B84BFF"),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(
            text=(
                f"Você é o membro nº {member.guild.member_count or 0} • Connect Club"
                if is_join
                else "A porta do Connect Club fica aberta • Roxy"
            )
        )
        if self.bot.user is not None:
            embed.set_author(name="CONNECT CLUB • ROXY", icon_url=self.bot.user.display_avatar.url)

        banner = BANNER_PATHS[event_type]
        filename = "roxy-welcome.png" if is_join else "roxy-goodbye.png"
        if banner.is_file():
            embed.set_image(url=f"attachment://{filename}")
            file = discord.File(banner, filename=filename)
            allowed = discord.AllowedMentions(users=[member] if is_join else False, roles=False, everyone=False)
            await channel.send(embed=embed, file=file, allowed_mentions=allowed)
        else:
            log.error("Banner não encontrado: %s", banner)
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        return True
