"""Painel, pedidos privados e cupom de uso único da Storeclub."""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata

import discord
from discord.ext import commands

from ..database import Database
from ..utils.componentes import COR_ROXY, criar_aviso, responder
from ..utils.envio import PASTA_BANNERS, buscar_canal
from ..utils.paineis_booster import publicar_painel

log = logging.getLogger(__name__)

# ─── CONFIGURAÇÃO E TEXTOS EDITÁVEIS DA STORECLUB ────────────────────────
CANAL_LOJA_ID = 1588296527086878912
CATEGORIA_LOJA_ID = 1588296145371791420
# Reservados para as próximas etapas do sistema.
CANAL_PROMOCOES_ID = 1588313446166953984
CANAL_AVALIACOES_ID = 1588313371500085359
BANNER_STORECLUB = PASTA_BANNERS / "storeclub.png"

PAINEL_TITULO = "STORECLUB"
PAINEL_DESCRICAO = (
    "<a:lucidanimed:1588288345748938935> Sua próxima descoberta começa aqui.\n"
    "<a:lucidanimed:1588288345748938935> Explore a vitrine do **Connect Club** e encontre algo com a sua cara."
)
PAINEL_INSTRUCOES = (
    "<a:lucidanimed:1588288345748938935> Toque em **Comprar** para enviar um pedido privado à equipe.\n"
    "<a:lucidanimed:1588288345748938935> Toque em **Cupom** para consultar o desconto ativo."
)
PAINEL_NOTA = "-# O cupom ativo pode ser usado uma vez por pessoa."
PAINEL_COR = COR_ROXY

BOTAO_COMPRAR_TEXTO = "Comprar"
BOTAO_COMPRAR_EMOJI = "<:bolsadedinheiro:1588743597161709621>"
BOTAO_CUPOM_TEXTO = "Cupom"
BOTAO_CUPOM_EMOJI = "<:pureza_g:1588743598742966393>"

CUPOM_CODIGO = "STORECLUB5"
CUPOM_DESCONTO_PERCENTUAL = 5
CUPOM_TITULO = "Cupom ativo da Storeclub"
CUPOM_DESCRICAO = (
    f"`🎟️` Código: **`{CUPOM_CODIGO}`**\n"
    f"`💜` Desconto: **{CUPOM_DESCONTO_PERCENTUAL}%** em qualquer compra.\n"
    "Válido uma vez por pessoa. Informe o código no pedido ele fica reservado enquanto a equipe atende "
    "e só é consumido quando a compra é confirmada."
)

FORMULARIO_TITULO = "Pedido de compra"
PEDIDO_TITULO = "Pedido recebido"
PEDIDO_SEM_CUPOM = "Nenhum cupom foi aplicado a este pedido."
PEDIDO_CUPOM_RESERVADO = (
    f"`🎟️` Cupom `{CUPOM_CODIGO}` reservado: **{CUPOM_DESCONTO_PERCENTUAL}% de desconto**. "
    "A equipe confirma o uso ao concluir a compra."
)
PEDIDO_CUPOM_INDISPONIVEL = (
    f"`⚠️` `{CUPOM_CODIGO}` já foi usado ou está reservado em outro pedido seu. "
    "Este pedido segue sem o desconto."
)
PEDIDO_CUPOM_INVALIDO = "`⚠️` O código informado não foi reconhecido. Este pedido segue sem desconto."

CUSTOM_COMPRAR = "roxy:storeclub:comprar:v1"
CUSTOM_CUPOM = "roxy:storeclub:cupom:v1"
CUSTOM_CONCLUIR = "roxy:storeclub:concluir:v1"
CUSTOM_CANCELAR = "roxy:storeclub:cancelar:v1"
MARCADOR_TICKET = re.compile(
    r"roxy-storeclub:v1:user=(\d+);status=(open|completed|cancelled);coupon=([A-Z0-9_-]{1,32}|-)"
)


def _texto_seguro(texto: str, limite: int = 120) -> str:
    texto = discord.utils.escape_markdown(" ".join(texto.strip().split())[:limite])
    return re.sub(r"@(?=everyone\b|here\b|[!&]?\d)", "@\u200b", texto, flags=re.IGNORECASE)


def _slug(nome: str) -> str:
    simples = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", simples).strip("-")[:32] or "membro"


def _marcador(user_id: int, *, status: str = "open", cupom: str = "-") -> str:
    return f"roxy-storeclub:v1:user={user_id};status={status};coupon={cupom}"


def _dados_ticket(canal: discord.TextChannel) -> tuple[int, str, str] | None:
    match = MARCADOR_TICKET.search(canal.topic or "")
    if match is None:
        return None
    cupom = "" if match.group(3) == "-" else match.group(3)
    return int(match.group(1)), match.group(2), cupom


async def _liberar_cupom_com_seguranca(database: Database, guild_id: int, user_id: int) -> None:
    try:
        await database.release_storeclub_coupon(guild_id, user_id, CUPOM_CODIGO)
    except Exception:
        log.exception("Não consegui liberar o cupom reservado de %s no servidor %s", user_id, guild_id)


def _container_painel_storeclub(imagem_url: str) -> discord.ui.Container:
    painel = discord.ui.Container(accent_color=PAINEL_COR)
    painel.add_item(
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(imagem_url, description="Roxy apresenta a vitrine Storeclub")
        )
    )
    painel.add_item(
        discord.ui.TextDisplay(
            f"## ╭・˚₊‧꒰ა ୨ৎ {PAINEL_TITULO} ໒꒱ ‧₊˚・╮\n\n{PAINEL_DESCRICAO}"
        )
    )
    painel.add_item(discord.ui.Separator())
    painel.add_item(discord.ui.TextDisplay(PAINEL_INSTRUCOES))
    painel.add_item(discord.ui.Separator(visible=False))
    painel.add_item(discord.ui.TextDisplay(PAINEL_NOTA))
    painel.add_item(
        discord.ui.ActionRow(
            BotaoComprar(),
            BotaoCupom(),
        )
    )
    return painel


def criar_painel_storeclub(imagem_url: str) -> discord.ui.LayoutView:
    return discord.ui.LayoutView(timeout=None).add_item(_container_painel_storeclub(imagem_url))


def criar_cartao_cupom() -> discord.ui.LayoutView:
    cartao = discord.ui.Container(accent_color=PAINEL_COR)
    cartao.add_item(discord.ui.TextDisplay(f"## 🎟️ {CUPOM_TITULO}"))
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(discord.ui.TextDisplay(CUPOM_DESCRICAO))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def criar_cartao_pedido(
    membro: discord.Member,
    produto: str,
    *,
    cupom_status: str,
    cog: Storeclub,
) -> discord.ui.LayoutView:
    cartao = discord.ui.Container(accent_color=PAINEL_COR)
    cartao.add_item(discord.ui.TextDisplay(f"## 🛍️ {PEDIDO_TITULO}"))
    cartao.add_item(
        discord.ui.TextDisplay(
            f"**Cliente:** {membro.mention}\n"
            f"**Produto ou serviço:** {_texto_seguro(produto)}\n\n"
            f"{cupom_status}\n\n"
            "A equipe vai confirmar disponibilidade, valor e forma de pagamento neste canal."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "Quando a compra for concluída, a equipe confirma abaixo. Se o pedido não seguir, cancele para liberar "
            "o cupom reservado."
        )
    )
    cartao.add_item(discord.ui.ActionRow(BotaoConcluir(cog), BotaoCancelar(cog)))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


class BotaoComprar(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label=BOTAO_COMPRAR_TEXTO,
            emoji=BOTAO_COMPRAR_EMOJI,
            style=discord.ButtonStyle.primary,
            custom_id=CUSTOM_COMPRAR,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = interaction.client.get_cog("Storeclub")
        if not isinstance(cog, Storeclub):
            await interaction.response.send_message(
                view=criar_aviso("O sistema de compras está iniciando. Tente novamente em instantes."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await cog.iniciar_compra(interaction)


class BotaoCupom(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label=BOTAO_CUPOM_TEXTO,
            emoji=BOTAO_CUPOM_EMOJI,
            style=discord.ButtonStyle.secondary,
            custom_id=CUSTOM_CUPOM,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            view=criar_cartao_cupom(),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class BotaoConcluir(discord.ui.Button):
    def __init__(self, cog: Storeclub) -> None:
        super().__init__(
            label="Confirmar compra",
            emoji="✅",
            style=discord.ButtonStyle.success,
            custom_id=CUSTOM_CONCLUIR,
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.finalizar_pedido(interaction, concluido=True)


class BotaoCancelar(discord.ui.Button):
    def __init__(self, cog: Storeclub) -> None:
        super().__init__(
            label="Cancelar pedido",
            emoji="✖️",
            style=discord.ButtonStyle.danger,
            custom_id=CUSTOM_CANCELAR,
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.finalizar_pedido(interaction, concluido=False)


class PainelStoreclubView(discord.ui.LayoutView):
    """Painel permanente da Storeclub com os dois botões públicos."""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.add_item(_container_painel_storeclub(f"attachment://{BANNER_STORECLUB.name}"))


class ControlesPedidoView(discord.ui.LayoutView):
    """Controles persistentes das solicitações de compra."""

    def __init__(self, cog: Storeclub) -> None:
        super().__init__(timeout=None)
        cartao = discord.ui.Container(accent_color=PAINEL_COR)
        cartao.add_item(
            discord.ui.ActionRow(BotaoConcluir(cog), BotaoCancelar(cog))
        )
        self.add_item(cartao)


class PedidoEncerradoView(discord.ui.LayoutView):
    def __init__(self, *, concluido: bool) -> None:
        super().__init__(timeout=None)
        cartao = discord.ui.Container(
            accent_color=discord.Colour.from_str("#52C878" if concluido else "#8B8B96")
        )
        titulo = "Compra confirmada" if concluido else "Pedido cancelado"
        mensagem = (
            "A equipe confirmou a compra. O cupom aplicado foi consumido."
            if concluido
            else "A solicitação foi cancelada. Se havia um cupom reservado, ele está liberado novamente."
        )
        cartao.add_item(discord.ui.TextDisplay(f"## {'✅' if concluido else '✖️'} {titulo}"))
        cartao.add_item(discord.ui.TextDisplay(mensagem))
        self.add_item(cartao)


class FormularioCompra(discord.ui.Modal):
    def __init__(self, cog: Storeclub) -> None:
        super().__init__(title=FORMULARIO_TITULO, custom_id="roxy:storeclub:pedido:v1")
        self.cog = cog
        self.produto = discord.ui.Label(
            text="Produto ou serviço",
            description="Escreva o que deseja comprar; a equipe confirma os detalhes.",
            component=discord.ui.TextInput(
                placeholder="Ex.: cargo personalizado",
                min_length=3,
                max_length=120,
            ),
        )
        self.cupom = discord.ui.Label(
            text="Cupom (opcional)",
            description="O cupom STORECLUB5 pode ser usado uma vez por pessoa.",
            component=discord.ui.TextInput(
                placeholder=CUPOM_CODIGO,
                required=False,
                max_length=32,
            ),
        )
        self.add_item(self.produto)
        self.add_item(self.cupom)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.criar_pedido(
            interaction,
            produto=self.produto.component.value.strip(),
            cupom=self.cupom.component.value.strip(),
        )


class Storeclub(commands.Cog):
    """Publica a vitrine e encaminha pedidos privados para a categoria da loja."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self._lock = asyncio.Lock()

    async def cog_load(self) -> None:
        self.bot.add_view(PainelStoreclubView())
        self.bot.add_view(ControlesPedidoView(self))

    @commands.command(name="painel-storeclub")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def painel_storeclub(self, ctx: commands.Context) -> None:
        canal = await buscar_canal(ctx.guild, CANAL_LOJA_ID)
        if not isinstance(canal, discord.TextChannel):
            await responder(ctx, f"Não encontrei o canal da Storeclub <#{CANAL_LOJA_ID}>.")
            return
        async with self._lock:
            publicado = await publicar_painel(
                canal,
                self.database,
                criar_painel_storeclub,
                atualizar=True,
                banner=BANNER_STORECLUB,
            )
        if publicado:
            await responder(ctx, f"Painel da Storeclub publicado ou atualizado em <#{CANAL_LOJA_ID}>.")
        else:
            await responder(
                ctx,
                "Não consegui publicar o painel. Confira `assets/banners/storeclub.png` e as permissões "
                "**Ver canal**, **Enviar mensagens**, **Anexar arquivos** e **Ver histórico**.",
            )

    async def iniciar_compra(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                view=criar_aviso("Os pedidos da Storeclub só podem ser abertos dentro do servidor."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        existente = self.ticket_aberto(interaction.guild, interaction.user.id)
        if existente is not None:
            await interaction.response.send_message(
                view=criar_aviso(f"Você já tem um pedido em andamento: {existente.mention}", titulo="Pedido encontrado"),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await interaction.response.send_modal(FormularioCompra(self))

    def ticket_aberto(self, guild: discord.Guild, user_id: int) -> discord.TextChannel | None:
        for canal in guild.text_channels:
            dados = _dados_ticket(canal)
            if dados is not None and dados[0] == user_id and dados[1] == "open":
                return canal
        return None

    async def criar_pedido(self, interaction: discord.Interaction, *, produto: str, cupom: str) -> None:
        guild = interaction.guild
        membro = interaction.user
        if guild is None or not isinstance(membro, discord.Member):
            await interaction.response.send_message(
                view=criar_aviso("Não consegui identificar seu servidor. Abra o pedido pelo painel da Storeclub."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        produto = produto.strip()
        if len(produto) < 3:
            await interaction.response.send_message(
                view=criar_aviso("Descreva o produto ou serviço com pelo menos três caracteres."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        categoria = guild.get_channel(CATEGORIA_LOJA_ID)
        if categoria is None:
            try:
                categoria = await guild.fetch_channel(CATEGORIA_LOJA_ID)
            except discord.HTTPException:
                categoria = None
        if not isinstance(categoria, discord.CategoryChannel):
            await interaction.followup.send(
                view=criar_aviso(f"Não encontrei a categoria da loja configurada como `{CATEGORIA_LOJA_ID}`."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        async with self._lock:
            existente = self.ticket_aberto(guild, membro.id)
            if existente is not None:
                await interaction.followup.send(
                    view=criar_aviso(f"Você já tem um pedido em andamento: {existente.mention}", titulo="Pedido encontrado"),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return

            codigo = cupom.strip().upper()
            cupom_status = PEDIDO_SEM_CUPOM
            cupom_reservado = False
            codigo_ticket = "-"
            if codigo:
                if codigo != CUPOM_CODIGO:
                    cupom_status = PEDIDO_CUPOM_INVALIDO

            overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                membro: discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    attach_files=True,
                    embed_links=True,
                ),
            }
            for role in guild.roles:
                if role.is_default():
                    continue
                perms = role.permissions
                if perms.administrator or perms.manage_channels or perms.manage_guild or perms.manage_messages:
                    overwrites[role] = discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                        read_message_history=True,
                        attach_files=True,
                        embed_links=True,
                    )
            if guild.me is not None:
                overwrites[guild.me] = discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    attach_files=True,
                    embed_links=True,
                    manage_channels=True,
                    manage_messages=True,
                )

            nome = f"compra-{_slug(membro.display_name)}-{str(membro.id)[-4:]}"[:95]
            canal: discord.TextChannel | None = None
            try:
                canal = await guild.create_text_channel(
                    nome,
                    category=categoria,
                    overwrites=overwrites,
                    topic=_marcador(membro.id),
                    reason=f"Pedido Storeclub aberto por {membro.id}",
                )
                if codigo == CUPOM_CODIGO:
                    cupom_reservado = await self.database.reserve_storeclub_coupon(
                        guild.id,
                        membro.id,
                        CUPOM_CODIGO,
                        ticket_channel_id=canal.id,
                    )
                    if cupom_reservado:
                        codigo_ticket = CUPOM_CODIGO
                        cupom_status = PEDIDO_CUPOM_RESERVADO
                    else:
                        cupom_status = PEDIDO_CUPOM_INDISPONIVEL
                    await canal.edit(topic=_marcador(membro.id, cupom=codigo_ticket))
                await canal.send(
                    view=criar_cartao_pedido(membro, produto, cupom_status=cupom_status, cog=self),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.Forbidden:
                if codigo == CUPOM_CODIGO:
                    await _liberar_cupom_com_seguranca(self.database, guild.id, membro.id)
                if canal is not None:
                    try:
                        await canal.delete(reason="Não foi possível iniciar o pedido Storeclub")
                    except discord.HTTPException:
                        log.exception("Não consegui limpar o pedido incompleto %s", canal.id)
                await interaction.followup.send(
                    view=criar_aviso(
                        "Não consegui abrir o canal privado. A Roxy precisa de **Gerenciar canais**, **Ver canais**, "
                        "**Enviar mensagens** e **Ler histórico** na categoria da loja."
                    ),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return
            except discord.HTTPException:
                if codigo == CUPOM_CODIGO:
                    await _liberar_cupom_com_seguranca(self.database, guild.id, membro.id)
                if canal is not None:
                    try:
                        await canal.delete(reason="Não foi possível iniciar o pedido Storeclub")
                    except discord.HTTPException:
                        log.exception("Não consegui limpar o pedido incompleto %s", canal.id)
                log.exception("Falha ao criar pedido Storeclub para %s", membro.id)
                await interaction.followup.send(
                    view=criar_aviso("O Discord não conseguiu abrir o pedido. Aguarde um pouco e tente novamente."),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return
            except Exception:
                if codigo == CUPOM_CODIGO:
                    await _liberar_cupom_com_seguranca(self.database, guild.id, membro.id)
                if canal is not None:
                    try:
                        await canal.delete(reason="Não foi possível verificar o cupom Storeclub")
                    except discord.HTTPException:
                        log.exception("Não consegui limpar o pedido incompleto %s", canal.id)
                log.exception("Falha ao registrar pedido Storeclub para %s", membro.id)
                await interaction.followup.send(
                    view=criar_aviso("Não consegui registrar o pedido agora. Tente novamente em instantes."),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return

        await interaction.followup.send(
            view=criar_aviso(f"Seu pedido privado foi aberto: {canal.mention}", titulo="Pedido enviado"),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def finalizar_pedido(self, interaction: discord.Interaction, *, concluido: bool) -> None:
        canal = interaction.channel
        if not isinstance(canal, discord.TextChannel):
            await interaction.response.send_message(
                view=criar_aviso("Não encontrei o canal deste pedido."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        dados = _dados_ticket(canal)
        if dados is None:
            await interaction.response.send_message(
                view=criar_aviso("Este não é um pedido da Storeclub."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        user_id, status, codigo = dados
        if status != "open":
            await interaction.response.send_message(
                view=criar_aviso("Este pedido já foi encerrado."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        staff = isinstance(interaction.user, discord.Member) and (
            interaction.user.guild_permissions.administrator
            or interaction.user.guild_permissions.manage_channels
            or interaction.user.guild_permissions.manage_guild
            or interaction.user.guild_permissions.manage_messages
        )
        if concluido and not staff:
            await interaction.response.send_message(
                view=criar_aviso("A equipe da loja precisa confirmar a conclusão da compra."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        if not concluido and interaction.user.id != user_id and not staff:
            await interaction.response.send_message(
                view=criar_aviso("Só quem abriu o pedido e a equipe podem cancelá-lo."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        novo_status = "completed" if concluido else "cancelled"
        membro = canal.guild.get_member(user_id)
        anterior = canal.overwrites_for(membro) if membro is not None else None
        nome_anterior = canal.name
        topico_anterior = canal.topic
        try:
            if membro is not None:
                await canal.set_permissions(
                    membro,
                    view_channel=True,
                    send_messages=False,
                    reason=f"Pedido Storeclub encerrado por {interaction.user.id}",
                )
            await canal.edit(
                name=f"{'concluida' if concluido else 'cancelada'}-{canal.name}"[:95],
                topic=_marcador(user_id, status=novo_status, cupom=codigo or "-"),
                reason=f"Pedido Storeclub encerrado por {interaction.user.id}",
            )
            if codigo:
                if concluido:
                    atualizado = await self.database.confirm_storeclub_coupon(canal.guild.id, user_id, codigo)
                else:
                    atualizado = await self.database.release_storeclub_coupon(canal.guild.id, user_id, codigo)
                if not atualizado:
                    raise RuntimeError("O registro do cupom não está reservado para este pedido.")
        except discord.Forbidden:
            if membro is not None and anterior is not None:
                try:
                    await canal.set_permissions(membro, overwrite=anterior)
                except discord.HTTPException:
                    log.exception("Não consegui restaurar permissões do pedido %s", canal.id)
            await interaction.followup.send(
                view=criar_aviso("Não consegui encerrar o pedido. Confira se a Roxy tem **Gerenciar canais**."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        except discord.HTTPException:
            if membro is not None and anterior is not None:
                try:
                    await canal.set_permissions(membro, overwrite=anterior)
                except discord.HTTPException:
                    log.exception("Não consegui restaurar permissões do pedido %s", canal.id)
            log.exception("Falha ao encerrar pedido Storeclub %s", canal.id)
            await interaction.followup.send(
                view=criar_aviso("O Discord não concluiu o encerramento. Tente novamente em instantes."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        except Exception:
            log.exception("Falha ao atualizar o pedido ou o cupom Storeclub %s", canal.id)
            try:
                await canal.edit(name=nome_anterior, topic=topico_anterior)
                if membro is not None and anterior is not None:
                    await canal.set_permissions(membro, overwrite=anterior)
            except discord.HTTPException:
                log.exception("Não consegui restaurar o pedido Storeclub %s após falha no cupom", canal.id)
            await interaction.followup.send(
                view=criar_aviso("Não consegui concluir a atualização do cupom. O pedido continua aberto."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        if interaction.message is not None:
            try:
                await interaction.message.edit(view=PedidoEncerradoView(concluido=concluido))
            except discord.HTTPException:
                log.exception("Não consegui atualizar os botões do pedido encerrado %s", canal.id)

        texto = "Compra confirmada e cupom consumido." if concluido and codigo else (
            "Compra confirmada." if concluido else "Pedido cancelado; o cupom reservado foi liberado."
        )
        await interaction.followup.send(
            view=criar_aviso(texto),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
