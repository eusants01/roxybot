import logging

import discord
from discord.ext import commands

from ..database import Database
from .boasvindas import BoasVindas
from .saida import Saida

log = logging.getLogger(__name__)


class SetupCommands(commands.Cog):
    """Comandos para configurar canais, textos e testes do sistema."""

    def __init__(
        self,
        bot: commands.Bot,
        database: Database,
        boasvindas: BoasVindas,
        saida: Saida,
    ) -> None:
        self.bot = bot
        self.database = database
        self.boasvindas = boasvindas
        self.saida = saida

    @commands.command(name="configurar-boasvindas")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def configurar_boasvindas(
        self, ctx: commands.Context, canal: discord.TextChannel
    ) -> None:
        await self.database.update_settings(ctx.guild.id, welcome_channel_id=canal.id)
        await ctx.reply(f"Canal de boas-vindas definido para {canal.mention}.", mention_author=False)

    @commands.command(name="configurar-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def configurar_saida(self, ctx: commands.Context, canal: discord.TextChannel) -> None:
        await self.database.update_settings(ctx.guild.id, leave_channel_id=canal.id)
        await ctx.reply(f"Canal de saída definido para {canal.mention}.", mention_author=False)

    @commands.command(name="texto-boasvindas")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def editar_texto_boasvindas(self, ctx: commands.Context, *, texto: str) -> None:
        await self._salvar_texto(ctx, "welcome_template", texto, "boas-vindas")

    @commands.command(name="texto-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def editar_texto_saida(self, ctx: commands.Context, *, texto: str) -> None:
        await self._salvar_texto(ctx, "leave_template", texto, "saída")

    async def _salvar_texto(
        self, ctx: commands.Context, campo: str, texto: str, tipo: str
    ) -> None:
        if len(texto) > 1200:
            await ctx.reply("O texto precisa ter no máximo 1.200 caracteres.", mention_author=False)
            return
        await self.database.update_settings(ctx.guild.id, **{campo: texto})
        await ctx.reply(
            f"Texto de {tipo} salvo. Placeholders: `{{user}}`, `{{user_name}}`, `{{server}}`, `{{member_count}}`.",
            mention_author=False,
        )

    @commands.command(name="teste-boasvindas")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def testar_boasvindas(
        self, ctx: commands.Context, membro: discord.Member | None = None
    ) -> None:
        alvo = membro or ctx.author
        enviado = await self.boasvindas.enviar(alvo)
        resposta = (
            "Teste real enviado no canal de boas-vindas configurado."
            if enviado
            else "Configure primeiro com `!configurar-boasvindas #canal`."
        )
        await ctx.reply(resposta, mention_author=False)

    @commands.command(name="teste-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def testar_saida(self, ctx: commands.Context, membro: discord.Member | None = None) -> None:
        alvo = membro or ctx.author
        enviado = await self.saida.enviar(alvo)
        resposta = (
            "Teste real enviado no canal de saída configurado."
            if enviado
            else "Configure primeiro com `!configurar-saida #canal`."
        )
        await ctx.reply(resposta, mention_author=False)

    @commands.command(name="config-roxy")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def mostrar_configuracao(self, ctx: commands.Context) -> None:
        configuracao = await self.database.get_settings(ctx.guild.id)
        boasvindas = (
            f"<#{configuracao.welcome_channel_id}>"
            if configuracao.welcome_channel_id
            else "não definido"
        )
        saida = (
            f"<#{configuracao.leave_channel_id}>"
            if configuracao.leave_channel_id
            else "não definido"
        )
        entradas, saidas = await self.database.event_counts(ctx.guild.id)
        embed = discord.Embed(
            title="Configuração da Roxy",
            color=discord.Color.from_str("#B84BFF"),
        )
        embed.add_field(name="Boas-vindas", value=boasvindas, inline=True)
        embed.add_field(name="Saída", value=saida, inline=True)
        embed.add_field(name="Registros", value=f"{entradas} entradas • {saidas} saídas", inline=False)
        await ctx.reply(embed=embed, mention_author=False)

    async def cog_command_error(
        self, ctx: commands.Context, erro: commands.CommandError
    ) -> None:
        if isinstance(erro, commands.MissingPermissions):
            await ctx.reply(
                "Só alguém com **Gerenciar Servidor** pode alterar essa configuração.",
                mention_author=False,
            )
            return
        if isinstance(erro, commands.MissingRequiredArgument):
            await ctx.reply("Informe o canal ou texto. Consulte `!ajuda-roxy`.", mention_author=False)
            return
        if isinstance(erro, commands.BadArgument):
            await ctx.reply(
                "Não reconheci esse canal ou membro. Mencione um canal de texto ou membro válido.",
                mention_author=False,
            )
            return
        if isinstance(erro, commands.NoPrivateMessage):
            return
        log.error(
            "Falha em comando de configuração da Roxy: %s",
            erro,
            exc_info=(type(erro), erro, erro.__traceback__),
        )
        await ctx.reply("Ocorreu um erro ao salvar essa configuração. Tente novamente.", mention_author=False)

    @commands.command(name="ajuda-roxy")
    @commands.guild_only()
    async def ajuda_roxy(self, ctx: commands.Context) -> None:
        embed = discord.Embed(title="Comandos da Roxy", color=discord.Color.from_str("#B84BFF"))
        embed.description = (
            "`!configurar-boasvindas #canal` — escolhe o canal de entrada\n"
            "`!configurar-saida #canal` — escolhe o canal de saída\n"
            "`!teste-boasvindas [@membro]` — envia um teste real\n"
            "`!teste-saida [@membro]` — envia um teste real\n"
            "`!texto-boasvindas <texto>` — personaliza a mensagem\n"
            "`!texto-saida <texto>` — personaliza a mensagem\n"
            "`!config-roxy` — mostra canais e contagem registrada\n\n"
            "Placeholders: `{user}`, `{user_name}`, `{server}`, `{member_count}`."
        )
        await ctx.reply(embed=embed, mention_author=False)
