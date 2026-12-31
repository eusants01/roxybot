import logging

import discord
from discord.ext import commands

from ..database import Database
from .greetings import Greetings

log = logging.getLogger(__name__)


class SetupCommands(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database, greetings: Greetings) -> None:
        self.bot = bot
        self.database = database
        self.greetings = greetings

    @commands.command(name="configurar-boasvindas")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def configure_welcome(self, ctx: commands.Context, channel: discord.TextChannel) -> None:
        await self.database.update_settings(ctx.guild.id, welcome_channel_id=channel.id)
        await ctx.reply(f"Canal de boas-vindas definido para {channel.mention}.", mention_author=False)

    @commands.command(name="configurar-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def configure_leave(self, ctx: commands.Context, channel: discord.TextChannel) -> None:
        await self.database.update_settings(ctx.guild.id, leave_channel_id=channel.id)
        await ctx.reply(f"Canal de saída definido para {channel.mention}.", mention_author=False)

    @commands.command(name="texto-boasvindas")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def edit_welcome_text(self, ctx: commands.Context, *, text: str) -> None:
        if len(text) > 1200:
            await ctx.reply("O texto precisa ter no máximo 1.200 caracteres.", mention_author=False)
            return
        await self.database.update_settings(ctx.guild.id, welcome_template=text)
        await ctx.reply("Texto de boas-vindas salvo. Placeholders: `{user}`, `{user_name}`, `{server}`, `{member_count}`.", mention_author=False)

    @commands.command(name="texto-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def edit_leave_text(self, ctx: commands.Context, *, text: str) -> None:
        if len(text) > 1200:
            await ctx.reply("O texto precisa ter no máximo 1.200 caracteres.", mention_author=False)
            return
        await self.database.update_settings(ctx.guild.id, leave_template=text)
        await ctx.reply("Texto de saída salvo. Placeholders: `{user}`, `{user_name}`, `{server}`, `{member_count}`.", mention_author=False)

    @commands.command(name="teste-boasvindas")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def test_welcome(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        target = member or ctx.author
        sent = await self.greetings.send_event(target, "join")
        if sent:
            await ctx.reply("Teste real enviado no canal de boas-vindas configurado.", mention_author=False)
        else:
            await ctx.reply("Configure primeiro com `!configurar-boasvindas #canal`.", mention_author=False)

    @commands.command(name="teste-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def test_leave(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        target = member or ctx.author
        sent = await self.greetings.send_event(target, "leave")
        if sent:
            await ctx.reply("Teste real enviado no canal de saída configurado.", mention_author=False)
        else:
            await ctx.reply("Configure primeiro com `!configurar-saida #canal`.", mention_author=False)

    @commands.command(name="config-roxy")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def show_config(self, ctx: commands.Context) -> None:
        settings = await self.database.get_settings(ctx.guild.id)
        welcome = f"<#{settings.welcome_channel_id}>" if settings.welcome_channel_id else "não definido"
        leave = f"<#{settings.leave_channel_id}>" if settings.leave_channel_id else "não definido"
        join_total, leave_total = await self.database.event_counts(ctx.guild.id)
        embed = discord.Embed(title="Configuração da Roxy", color=discord.Color.from_str("#B84BFF"))
        embed.add_field(name="Boas-vindas", value=welcome, inline=True)
        embed.add_field(name="Saída", value=leave, inline=True)
        embed.add_field(name="Registros", value=f"{join_total} entradas • {leave_total} saídas", inline=False)
        await ctx.reply(embed=embed, mention_author=False)

    async def cog_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.MissingPermissions):
            await ctx.reply("Só alguém com **Gerenciar Servidor** pode alterar essa configuração.", mention_author=False)
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.reply("Informe o canal ou texto. Consulte `!ajuda-roxy`.", mention_author=False)
            return
        if isinstance(error, commands.BadArgument):
            await ctx.reply("Não reconheci esse canal ou membro. Mencione um canal de texto ou membro válido.", mention_author=False)
            return
        if isinstance(error, commands.NoPrivateMessage):
            return
        log.error(
            "Falha em comando de configuração da Roxy: %s",
            error,
            exc_info=(type(error), error, error.__traceback__),
        )
        await ctx.reply("Ocorreu um erro ao salvar essa configuração. Tente novamente.", mention_author=False)

    @commands.command(name="ajuda-roxy")
    @commands.guild_only()
    async def help_roxy(self, ctx: commands.Context) -> None:
        embed = discord.Embed(title="Comandos da Roxy", color=discord.Color.from_str("#B84BFF"))
        embed.description = (
            "`!configurar-boasvindas #canal` — escolhe o canal de entrada\n"
            "`!configurar-saida #canal` — escolhe o canal de saída\n"
            "`!teste-boasvindas [@membro]` — envia um teste real\n"
            "`!teste-saida [@membro]` — envia um teste real\n"
            "`!texto-boasvindas <texto>` — personaliza a mensagem\n"
            "`!texto-saida <texto>` — personaliza a mensagem\n"
            "`!config-roxy` — mostra canais e contagem registrada\n\n"
            "Placeholders de texto: `{user}`, `{user_name}`, `{server}`, `{member_count}`."
        )
        await ctx.reply(embed=embed, mention_author=False)
