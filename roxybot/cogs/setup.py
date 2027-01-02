"""Comandos de configuração, personalização e teste."""

import discord
from discord.ext import commands

from ..database import Database
from ..utils.componentes import responder
from . import boasvindas as cog_boasvindas
from . import notificarbooster as cog_notificarbooster
from . import saida as cog_saida
from . import vantagensbooster as cog_vantagensbooster
from .boasvindas import BoasVindas
from .saida import Saida


class SetupCommands(commands.Cog):
    """Comandos para configurar canais, textos e testes do sistema."""

    def __init__(
        self,
        database: Database,
        boasvindas: BoasVindas,
        saida: Saida,
    ) -> None:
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
        self, ctx: commands.Context, membro: discord.Member = commands.Author
    ) -> None:
        enviado = await self.boasvindas.enviar(membro)
        resposta = (
            "Teste real enviado no canal de boas-vindas configurado."
            if enviado
            else f"Não consegui enviar. Confira o canal em `{ctx.clean_prefix}configurar-boasvindas #canal` e minhas permissões nele."
        )
        await responder(ctx, resposta)

    @commands.command(name="teste-saida")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def testar_saida(
        self, ctx: commands.Context, membro: discord.Member = commands.Author
    ) -> None:
        enviado = await self.saida.enviar(membro)
        resposta = (
            "Teste real enviado no canal de saída configurado."
            if enviado
            else f"Não consegui enviar. Confira o canal em `{ctx.clean_prefix}configurar-saida #canal` e minhas permissões nele."
        )
        await responder(ctx, resposta)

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

    @commands.command(name="ajuda-roxy")
    @commands.guild_only()
    async def ajuda_roxy(self, ctx: commands.Context) -> None:
        p = ctx.clean_prefix
        await responder(
            ctx,
            "**Canais**\n"
            f"`{p}configurar-boasvindas #canal` — escolhe o canal de entrada\n"
            f"`{p}configurar-saida #canal` — escolhe o canal de saída\n"
            f"`{p}config-roxy` — mostra os canais e a contagem registrada\n\n"
            "**Mensagens**\n"
            f"`{p}texto-boasvindas <texto>` — personaliza a entrada\n"
            f"`{p}texto-saida <texto>` — personaliza a saída\n"
            "-# Use `padrão` como texto para restaurar a mensagem original.\n"
            "-# Campos: `{user}`, `{user_name}`, `{server}`, `{member_count}`.\n\n"
            "**Administração** (no canal da gerência)\n"
            f"`{p}protecao [avisar|automatico|desligada]` — spam, golpe e raid\n"
            f"`{p}protecao convites [bloquear|liberar]` — convites de outros servidores\n"
            f"`{p}ficha @membro` — conta, cargos e histórico\n"
            f"`{p}pedidos` — medidas esperando confirmação\n"
            f"`{p}relatorio [dias]` — movimento do servidor\n"
            f"`{p}configurar-registro #canal` — mensagens apagadas, punições e cargos\n\n"
            "**Boosters**\n"
            f"`{p}painel-vantagens` — envia ou atualiza o painel de vantagens\n\n"
            "**Parcerias**\n"
            f"`{p}painel-parcerias` — envia ou atualiza o painel no canal de solicitação\n\n"
            "**Storeclub**\n"
            f"`{p}painel-storeclub` — envia ou atualiza a vitrine da loja\n"
            f"`{p}painel-cupons` — gestão de cupons e produtos (chefia de vendas)\n"
            f"`{p}vendas [dias]`, `{p}pedido número` — resumo das vendas e situação de um pedido\n"
            f"`{p}teste-loja`, `{p}teste-cupom código`, `{p}teste-venda`, `{p}teste-pix`, `{p}teste-pedido [cupom]`\n\n"
            "**Conversa** (no canal da gerência)\n"
            "Me chame pelo nome, me mencione ou responda uma mensagem minha.\n"
            f"`{p}roxy-ia [ligar|desligar]` — estado, gasto do dia e chave geral\n"
            f"`{p}canais-roxy [liberar|remover] #canal` — onde eu converso com os membros\n"
            f"`{p}sotaque [nome] [leve|medio|forte]` — mostra ou troca meu sotaque\n"
            f"`{p}memorias [apagar|ligar|desligar]` — o que eu guardo de você\n"
            f"`{p}ensinamentos [apagar|publicar|ocultar] número` — o que me ensinaram\n\n"
            "**Testes**\n"
            f"`{p}teste-boasvindas [@membro]`, `{p}teste-saida [@membro]`, "
            f"`{p}teste-booster [@membro]`",
            titulo="Comandos da Roxy",
        )
