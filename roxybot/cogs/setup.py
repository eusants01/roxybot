"""Comandos de configuração, personalização e teste."""

import asyncio
import logging
import math

import discord
from discord.ext import commands

from ..database import Database
from ..utils.componentes import responder
from . import boasvindas as cog_boasvindas
from . import notificarbooster as cog_notificarbooster
from . import saida as cog_saida
from . import vantagensbooster as cog_vantagensbooster
from .boasvindas import BoasVindas
from .notificarbooster import NotificarBooster
from .saida import Saida
from .vantagensbooster import VantagensBooster

log = logging.getLogger(__name__)


class SetupCommands(commands.Cog):
    """Comandos para configurar canais, textos e testes do sistema."""

    def __init__(
        self,
        database: Database,
        boasvindas: BoasVindas,
        saida: Saida,
        vantagens_booster: VantagensBooster,
        notificar_booster: NotificarBooster,
    ) -> None:
        self.database = database
        self.boasvindas = boasvindas
        self.saida = saida
        self.vantagens_booster = vantagens_booster
        self.notificar_booster = notificar_booster
        self._painel_lock = asyncio.Lock()
        self._comandos_por_usuario = commands.CooldownMapping.from_cooldown(
            2, 5.0, commands.BucketType.user
        )

    async def cog_check(self, ctx: commands.Context) -> bool:
        """Segura rajadas de comandos sem bloquear o restante do bot."""
        bucket = self._comandos_por_usuario.get_bucket(ctx.message)
        retry_after = bucket.update_rate_limit()
        if retry_after:
            raise commands.CommandOnCooldown(
                bucket, retry_after, commands.BucketType.user
            )
        return True

    @commands.command(name="configurar-boasvindas")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def configurar_boasvindas(
        self, ctx: commands.Context, canal: discord.TextChannel
    ) -> None:
        await self.database.update_settings(ctx.guild.id, welcome_channel_id=canal.id)
        await responder(ctx, f"Canal de boas-vindas definido para {canal.mention}.")

    @commands.command(name="configurar-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def configurar_saida(self, ctx: commands.Context, canal: discord.TextChannel) -> None:
        await self.database.update_settings(ctx.guild.id, leave_channel_id=canal.id)
        await responder(ctx, f"Canal de saída definido para {canal.mention}.")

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

    async def _salvar_texto(self, ctx: commands.Context, campo: str, texto: str, tipo: str) -> None:
        if texto.strip().casefold() in {"padrão", "padrao"}:
            await self.database.update_settings(ctx.guild.id, **{campo: ""})
            await responder(ctx, f"Mensagem padrão de {tipo} restaurada.")
            return
        if len(texto) > 1200:
            await responder(ctx, "O texto precisa ter no máximo 1.200 caracteres.")
            return
        await self.database.update_settings(ctx.guild.id, **{campo: texto})
        await responder(
            ctx,
            f"Texto de {tipo} salvo. Placeholders: `{{user}}`, `{{user_name}}`, `{{server}}`, `{{member_count}}`.",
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
            else "Não consegui enviar. Confira o canal em `!configurar-boasvindas #canal` e minhas permissões nele."
        )
        await responder(ctx, resposta)

    @commands.command(name="teste-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def testar_saida(
        self, ctx: commands.Context, membro: discord.Member | None = None
    ) -> None:
        alvo = membro or ctx.author
        enviado = await self.saida.enviar(alvo)
        resposta = (
            "Teste real enviado no canal de saída configurado."
            if enviado
            else "Não consegui enviar. Confira o canal em `!configurar-saida #canal` e minhas permissões nele."
        )
        await responder(ctx, resposta)

    @commands.command(name="painel-boosters")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def atualizar_paineis_booster(self, ctx: commands.Context) -> None:
        """Atualiza os painéis separados de impulsos e de vantagens."""
        async with self._painel_lock:
            painel_impulsos = await self.notificar_booster.publicar_painel(substituir=True)
            painel_vantagens = await self.vantagens_booster.publicar_painel(substituir=True)
        resposta_impulsos = "atualizado" if painel_impulsos else "não consegui atualizar"
        resposta_vantagens = "atualizado" if painel_vantagens else "não consegui atualizar"
        await responder(
            ctx,
            f"**Mural de impulsos:** {resposta_impulsos}.\n"
            f"**Painel de vantagens:** {resposta_vantagens}.",
            titulo="Painéis de apoio",
        )

    @commands.command(name="config-roxy")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def mostrar_configuracao(self, ctx: commands.Context) -> None:
        configuracao = await self.database.get_settings(ctx.guild.id)
        canal_boasvindas = configuracao.welcome_channel_id or cog_boasvindas.CANAL_ID
        canal_saida = configuracao.leave_channel_id or cog_saida.CANAL_ID
        entradas, saidas = await self.database.event_counts(ctx.guild.id)
        await responder(
            ctx,
            f"**Boas-vindas:** <#{canal_boasvindas}>\n"
            f"**Saída:** <#{canal_saida}>\n"
            f"**Mural de impulsos:** <#{cog_notificarbooster.CANAL_IMPULSOS_ID}>\n"
            f"**Benefícios Booster:** <#{cog_vantagensbooster.CANAL_BENEFICIOS_ID}>\n"
            f"**Registros:** {entradas} entradas • {saidas} saídas",
            titulo="Configuração da Roxy",
        )

    async def cog_command_error(self, ctx: commands.Context, erro: commands.CommandError) -> None:
        if isinstance(erro, commands.CommandOnCooldown):
            segundos = max(1, math.ceil(erro.retry_after))
            await responder(ctx, f"Aguarde **{segundos}s** antes de usar outro comando novamente.")
            return
        if isinstance(erro, commands.MissingPermissions):
            await responder(
                ctx,
                "Só alguém com **Gerenciar Servidor** pode alterar essa configuração.",
            )
            return
        if isinstance(erro, commands.MissingRequiredArgument):
            await responder(ctx, "Informe o canal ou texto. Consulte `!ajuda-roxy`.")
            return
        if isinstance(erro, commands.BadArgument):
            await responder(
                ctx,
                "Não reconheci esse canal ou membro. Mencione um canal de texto ou membro válido.",
            )
            return
        if isinstance(erro, commands.NoPrivateMessage):
            return
        log.error(
            "Falha em comando de configuração da Roxy: %s",
            erro,
            exc_info=(type(erro), erro, erro.__traceback__),
        )
        await responder(ctx, "Ocorreu um erro ao salvar essa configuração. Tente novamente.")

    @commands.command(name="ajuda-roxy")
    @commands.guild_only()
    async def ajuda_roxy(self, ctx: commands.Context) -> None:
        await responder(
            ctx,
            "`!configurar-boasvindas #canal` — escolhe o canal de entrada\n"
            "`!configurar-saida #canal` — escolhe o canal de saída\n"
            "`!teste-boasvindas [@membro]` — envia um teste real\n"
            "`!teste-saida [@membro]` — envia um teste real\n"
            "`!teste-booster [@membro]` — envia um teste real ao mural de impulsos\n"
            "`!texto-boasvindas <texto>` — personaliza a mensagem\n"
            "`!texto-saida <texto>` — personaliza a mensagem\n"
            "`!painel-boosters` — atualiza os painéis separados de apoio\n"
            "Use `padrão` no lugar do texto para restaurar a mensagem original.\n"
            "`!config-roxy` — mostra canais e contagem registrada\n\n"
            "Placeholders: `{user}`, `{user_name}`, `{server}`, `{member_count}`.",
            titulo="Comandos da Roxy",
        )
