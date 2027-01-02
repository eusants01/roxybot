"""Tickets privados e triagem assistida para propostas de parceria."""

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

log = logging.getLogger(__name__)

CANAL_INFORMACOES_ID = 1588003687245025382
CANAL_SOLICITAR_ID = 1588004311349207134
BANNER = PASTA_BANNERS / "parcerias.png"

# ─── EDIÇÃO DO PAINEL DE PARCERIAS ───────────────────────────────────────
# Altere os textos, o botão e a cor aqui. O painel publicado usa estes valores.
PAINEL_TITULO = "୨ৎ SOLICITE UMA PARCERIA ୨ৎ"
PAINEL_DESCRICAO = (
    "`🌐` **Toda conexão pode abrir novas possibilidades.**\n"
    "*Apresente sua comunidade e conte como podemos construir uma parceria boa para os dois lados.*"
)
PAINEL_INSTRUCOES = (
    f"`✧` Confira os benefícios e requisitos em <#{CANAL_INFORMACOES_ID}>.\n"
    "`✧` Toque no botão abaixo e envie os dados da sua comunidade.\n"
    "`✧` Explique sua proposta com clareza; a equipe conversa com você pelo ticket."
)
PAINEL_NOTA = (
    "-# `𖹭` A Roxy organiza uma triagem inicial para facilitar o atendimento.\n"
    "-# A decisão final é sempre da equipe do Connect Club."
)
PAINEL_BOTAO_TEXTO = "Solicitar parceria"
PAINEL_BOTAO_EMOJI = "🤝"
PAINEL_COR = COR_ROXY

CUSTOM_ABRIR = "roxy:parcerias:abrir:v1"
CUSTOM_PERGUNTAR = "roxy:parcerias:perguntar:v1"
CUSTOM_FECHAR = "roxy:parcerias:fechar:v1"
MARCADOR = re.compile(r"roxy-parceria:v1:user=(\d+);status=(open|closed)")
COOLDOWN_AJUDA = 20.0


def _texto_seguro(texto: str, limite: int) -> str:
    """Evita Markdown quebrado e menções acionáveis em texto enviado por membros."""
    texto = " ".join(texto.strip().split())[:limite]
    texto = discord.utils.escape_markdown(texto)
    return re.sub(r"@(?=everyone\b|here\b|[!&]?\d)", "@\u200b", texto, flags=re.IGNORECASE)


def _topico(user_id: int, status: str = "open") -> str:
    return f"roxy-parceria:v1:user={user_id};status={status}"


def _dados_ticket(canal: discord.TextChannel) -> tuple[int, str] | None:
    match = MARCADOR.search(canal.topic or "")
    return (int(match.group(1)), match.group(2)) if match else None


def _slug(nome: str) -> str:
    simples = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", simples).strip("-")[:36] or "membro"


def _cartao_ticket(
    membro: discord.Member,
    *,
    comunidade: str,
    link: str,
    porte: str,
    proposta: str,
    cog: Parcerias,
) -> discord.ui.LayoutView:
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    cartao.add_item(discord.ui.TextDisplay("## 🤝 Proposta recebida"))
    cartao.add_item(
        discord.ui.TextDisplay(
            f"**Responsável:** {membro.mention}\n"
            f"**Comunidade:** {_texto_seguro(comunidade, 100)}\n"
            f"**Convite ou rede:** `{_texto_seguro(link, 200).replace('`', 'ˋ')}`\n"
            f"**Porte aproximado:** {_texto_seguro(porte or 'Não informado', 60)}\n\n"
            f"**Como a parceria funcionaria:**\n> {_texto_seguro(proposta, 900)}"
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "A equipe do Connect Club pode continuar o atendimento aqui. A Roxy fará uma triagem inicial; "
            "ela não aprova nem recusa parcerias automaticamente."
        )
    )
    cartao.add_item(
        discord.ui.ActionRow(
            BotaoPerguntarRoxy(cog),
            BotaoFecharParceria(cog),
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def _cartao_roxy(texto: str, *, titulo: str = "Apoio da Roxy") -> discord.ui.LayoutView:
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    cartao.add_item(discord.ui.TextDisplay(f"## 💜 {titulo}"))
    cartao.add_item(discord.ui.Separator())
    # Saída da IA não deve acionar pings; AllowedMentions.none() também é aplicado no envio.
    texto = re.sub(r"@(?=everyone\b|here\b|[!&]?\d)", "@\u200b", texto[:1800], flags=re.IGNORECASE)
    cartao.add_item(discord.ui.TextDisplay(texto or "Não consegui preparar uma resposta desta vez."))
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(discord.ui.TextDisplay("-# A avaliação e a decisão final pertencem à equipe do Connect Club."))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


class BotaoAbrirParceria(discord.ui.Button):
    def __init__(self, cog: Parcerias) -> None:
        super().__init__(
            label=PAINEL_BOTAO_TEXTO,
            emoji=PAINEL_BOTAO_EMOJI,
            style=discord.ButtonStyle.primary,
            custom_id=CUSTOM_ABRIR,
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.iniciar_formulario(interaction)


class BotaoPerguntarRoxy(discord.ui.Button):
    def __init__(self, cog: Parcerias) -> None:
        super().__init__(
            label="Perguntar à Roxy",
            emoji="💜",
            style=discord.ButtonStyle.secondary,
            custom_id=CUSTOM_PERGUNTAR,
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.iniciar_pergunta(interaction)


class BotaoFecharParceria(discord.ui.Button):
    def __init__(self, cog: Parcerias) -> None:
        super().__init__(
            label="Encerrar ticket",
            emoji="🔒",
            style=discord.ButtonStyle.danger,
            custom_id=CUSTOM_FECHAR,
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.encerrar_ticket(interaction)


class PainelParceriasView(discord.ui.LayoutView):
    """Layout persistente: o botão segue funcionando após reiniciar o processo."""

    def __init__(self, cog: Parcerias, imagem_url: str) -> None:
        super().__init__(timeout=None)
        cartao = discord.ui.Container(accent_color=PAINEL_COR)
        cartao.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(imagem_url)))
        cartao.add_item(
            discord.ui.TextDisplay(
                f"## ╭・˚₊‧꒰ა {PAINEL_TITULO} ໒꒱ ‧₊˚・╮\n\n"
                f"{PAINEL_DESCRICAO}"
            )
        )
        cartao.add_item(discord.ui.Separator())
        cartao.add_item(discord.ui.TextDisplay(PAINEL_INSTRUCOES))
        cartao.add_item(discord.ui.Separator(visible=False))
        cartao.add_item(discord.ui.TextDisplay(PAINEL_NOTA))
        cartao.add_item(discord.ui.ActionRow(BotaoAbrirParceria(cog)))
        self.add_item(cartao)


class ControlesTicketView(discord.ui.LayoutView):
    """Controles persistentes presentes nos tickets de parceria."""

    def __init__(self, cog: Parcerias) -> None:
        super().__init__(timeout=None)
        cartao = discord.ui.Container(accent_color=COR_ROXY)
        cartao.add_item(discord.ui.TextDisplay("## 🤝 Atendimento de parceria"))
        cartao.add_item(
            discord.ui.TextDisplay(
                "A equipe pode responder aqui. Use **Perguntar à Roxy** para receber ajuda com o processo ou "
                "**Encerrar ticket** quando o atendimento terminar."
            )
        )
        cartao.add_item(discord.ui.ActionRow(BotaoPerguntarRoxy(cog), BotaoFecharParceria(cog)))
        self.add_item(cartao)


class TicketEncerradoView(discord.ui.LayoutView):
    def __init__(self) -> None:
        super().__init__(timeout=None)
        cartao = discord.ui.Container(accent_color=discord.Colour.from_str("#8B8B96"))
        cartao.add_item(discord.ui.TextDisplay("## 🔒 Atendimento encerrado"))
        cartao.add_item(discord.ui.TextDisplay("Este ticket foi fechado. Para uma nova proposta, use o painel de parcerias."))
        self.add_item(cartao)


class FormularioParceria(discord.ui.Modal):
    def __init__(self, cog: Parcerias) -> None:
        super().__init__(title="Proposta de parceria", custom_id="roxy:parcerias:formulario:v1")
        self.cog = cog
        self.comunidade = discord.ui.Label(
            text="Nome da comunidade",
            description="Servidor, grupo ou projeto que está propondo a parceria.",
            component=discord.ui.TextInput(placeholder="Ex.: Comunidade Exemplo", max_length=80),
        )
        self.link = discord.ui.Label(
            text="Convite ou rede social",
            description="Link público para a equipe conhecer a comunidade.",
            component=discord.ui.TextInput(placeholder="https://discord.gg/...", max_length=200),
        )
        self.porte = discord.ui.Label(
            text="Porte aproximado",
            description="Quantidade aproximada de membros ou alcance.",
            component=discord.ui.TextInput(placeholder="Ex.: cerca de 500 membros", required=False, max_length=60),
        )
        self.proposta = discord.ui.Label(
            text="Como a parceria funcionaria?",
            description="Conte o que os dois servidores podem oferecer e combinar.",
            component=discord.ui.TextInput(
                style=discord.TextStyle.paragraph,
                placeholder="Explique a ideia, a divulgação e os projetos em conjunto...",
                min_length=20,
                max_length=900,
            ),
        )
        for campo in (self.comunidade, self.link, self.porte, self.proposta):
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        valores = {
            "comunidade": self.comunidade.component.value.strip(),
            "link": self.link.component.value.strip(),
            "porte": self.porte.component.value.strip(),
            "proposta": self.proposta.component.value.strip(),
        }
        if not valores["comunidade"] or not valores["link"] or len(valores["proposta"]) < 20:
            await interaction.response.send_message(
                view=criar_aviso("Complete os campos obrigatórios e explique a proposta com um pouco mais de detalhe."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await self.cog.abrir_ticket(interaction, valores)


class PerguntaRoxyModal(discord.ui.Modal):
    def __init__(self, cog: Parcerias) -> None:
        super().__init__(title="Perguntar à Roxy", custom_id="roxy:parcerias:pergunta:v1")
        self.cog = cog
        self.pergunta = discord.ui.Label(
            text="Sua dúvida",
            description="Inclua o contexto necessário; evite enviar dados privados.",
            component=discord.ui.TextInput(
                style=discord.TextStyle.paragraph,
                placeholder="O que você gostaria de entender sobre a proposta?",
                min_length=3,
                max_length=700,
            ),
        )
        self.add_item(self.pergunta)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.responder_pergunta(interaction, self.pergunta.component.value.strip())


class Parcerias(commands.Cog):
    """Publica o painel e gerencia tickets privados de parceria."""

    def __init__(self, bot: commands.Bot, database: Database, conversa) -> None:
        self.bot = bot
        self.database = database
        self.conversa = conversa
        self._abertura_lock = asyncio.Lock()
        self._tarefas: set[asyncio.Task] = set()
        self._ultimas_perguntas: dict[tuple[int, int], float] = {}

    async def cog_load(self) -> None:
        self.bot.add_view(PainelParceriasView(self, f"attachment://{BANNER.name}"))
        self.bot.add_view(ControlesTicketView(self))

    async def cog_unload(self) -> None:
        for tarefa in tuple(self._tarefas):
            tarefa.cancel()
        if self._tarefas:
            await asyncio.gather(*self._tarefas, return_exceptions=True)

    @commands.command(name="painel-parcerias")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def painel_parcerias(self, ctx: commands.Context) -> None:
        """Envia ou atualiza o painel no canal de solicitação configurado."""
        canal = await buscar_canal(ctx.guild, CANAL_SOLICITAR_ID)
        if not isinstance(canal, discord.TextChannel):
            await responder(ctx, f"Não encontrei o canal de solicitação <#{CANAL_SOLICITAR_ID}>.")
            return
        if not BANNER.is_file():
            log.error("Banner de parceria não encontrado: %s", BANNER)
            await responder(
                ctx,
                "Não encontrei o banner em `assets/banners/parcerias.png`. Confira se o arquivo está nessa pasta "
                "e se foi incluído no Git antes de atualizar o Railway.",
            )
            return

        try:
            salvo = await self.database.get_panel_message_id(canal.id)
            mensagem = None
            if salvo is not None:
                try:
                    mensagem = await canal.fetch_message(salvo)
                except discord.NotFound:
                    mensagem = None
            if mensagem is None:
                mensagem = await canal.send(
                    view=PainelParceriasView(self, f"attachment://{BANNER.name}"),
                    file=discord.File(BANNER, filename=BANNER.name),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                await mensagem.edit(
                    attachments=[discord.File(BANNER, filename=BANNER.name)],
                    view=PainelParceriasView(self, f"attachment://{BANNER.name}"),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            await self.database.save_panel_message_id(canal.id, mensagem.id)
        except discord.Forbidden:
            log.exception("Sem permissões para publicar o painel de parcerias em %s", canal.id)
            await responder(
                ctx,
                f"Não consegui publicar em <#{CANAL_SOLICITAR_ID}>. Preciso de **Ver canal**, **Enviar mensagens**, "
                "**Anexar arquivos** e **Ler histórico** para atualizar o painel existente.",
            )
            return
        except discord.HTTPException:
            log.exception("Falha ao publicar o painel de parcerias em %s", canal.id)
            await responder(ctx, "O Discord recusou a publicação do painel. Confira as permissões e tente novamente em instantes.")
            return

        await responder(ctx, f"Painel de solicitação publicado ou atualizado em <#{CANAL_SOLICITAR_ID}>.")

    async def ticket_aberto(self, guild: discord.Guild, user_id: int) -> discord.TextChannel | None:
        for canal in guild.text_channels:
            dados = _dados_ticket(canal)
            if dados == (user_id, "open"):
                return canal
        return None

    async def iniciar_formulario(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                view=criar_aviso("Este painel só funciona dentro do Connect Club."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        existente = await self.ticket_aberto(interaction.guild, interaction.user.id)
        if existente is not None:
            await interaction.response.send_message(
                view=criar_aviso(f"Você já tem um atendimento em aberto: {existente.mention}", titulo="Ticket encontrado"),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await interaction.response.send_modal(FormularioParceria(self))

    async def abrir_ticket(self, interaction: discord.Interaction, valores: dict[str, str]) -> None:
        guild = interaction.guild
        membro = interaction.user
        if guild is None or not isinstance(membro, discord.Member):
            await interaction.response.send_message(
                view=criar_aviso("Não consegui identificar seu servidor. Abra a proposta pelo painel do Connect Club."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self._abertura_lock:
            existente = await self.ticket_aberto(guild, membro.id)
            if existente is not None:
                await interaction.followup.send(
                    view=criar_aviso(f"Seu atendimento já está aberto em {existente.mention}.", titulo="Ticket encontrado"),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return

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
                permissoes = role.permissions
                if (
                    permissoes.administrator
                    or permissoes.manage_channels
                    or permissoes.manage_guild
                    or permissoes.manage_messages
                ):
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

            painel = interaction.channel
            categoria = painel.category if isinstance(painel, discord.TextChannel) else None
            nome_canal = f"parceria-{_slug(membro.display_name)}-{str(membro.id)[-4:]}"[:95]
            canal: discord.TextChannel | None = None
            try:
                canal = await guild.create_text_channel(
                    nome_canal,
                    category=categoria,
                    overwrites=overwrites,
                    topic=_topico(membro.id),
                    reason=f"Proposta de parceria enviada por {membro.id}",
                )
                await canal.send(
                    view=_cartao_ticket(
                        membro,
                        comunidade=valores["comunidade"],
                        link=valores["link"],
                        porte=valores["porte"],
                        proposta=valores["proposta"],
                        cog=self,
                    ),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.Forbidden:
                log.exception("Sem permissão para criar ou iniciar ticket de parceria para %s", membro.id)
                if canal is not None:
                    try:
                        await canal.delete(reason="A abertura do ticket de parceria não pôde ser concluída")
                    except discord.HTTPException:
                        log.exception("Não consegui limpar o ticket incompleto %s", canal.id)
                await interaction.followup.send(
                    view=criar_aviso(
                        "Não consegui abrir o canal privado. A equipe precisa me dar **Gerenciar canais**, "
                        "**Ver canais**, **Enviar mensagens** e **Ler histórico** na categoria do painel."
                    ),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return
            except discord.HTTPException:
                log.exception("Falha ao abrir ticket de parceria para %s", membro.id)
                if canal is not None:
                    try:
                        await canal.delete(reason="A abertura do ticket de parceria não pôde ser concluída")
                    except discord.HTTPException:
                        log.exception("Não consegui limpar o ticket incompleto %s", canal.id)
                await interaction.followup.send(
                    view=criar_aviso("O Discord não conseguiu abrir o ticket. Aguarde um pouco e tente novamente."),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return

        await interaction.followup.send(
            view=criar_aviso(f"Seu ticket privado foi criado: {canal.mention}\nA Roxy está preparando a triagem inicial.", title="Proposta enviada"),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        tarefa = asyncio.create_task(
            self._analisar_proposta(
                canal,
                guild.id,
                membro.id,
                {
                    "comunidade": valores["comunidade"],
                    "porte": valores["porte"],
                    "proposta": valores["proposta"],
                },
            )
        )
        self._tarefas.add(tarefa)
        tarefa.add_done_callback(self._tarefas.discard)

    async def _analisar_proposta(
        self, canal: discord.TextChannel, guild_id: int, user_id: int, dados: dict[str, str]
    ) -> None:
        try:
            texto = await self.conversa.assistir_parceria(
                guild_id,
                user_id,
                acao="triagem",
                dados=dados,
            )
            estado = _dados_ticket(canal)
            if estado != (user_id, "open"):
                return
            if texto:
                await canal.send(
                    view=_cartao_roxy(texto, titulo="Triagem inicial da Roxy"),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                await canal.send(
                    view=criar_aviso(
                        "A equipe já pode seguir com o atendimento. A triagem automática está indisponível ou pausada no momento.",
                        titulo="Atendimento em andamento",
                    ),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
        except asyncio.CancelledError:
            raise
        except discord.HTTPException:
            log.exception("Não consegui publicar a triagem de parceria no canal %s", canal.id)
        except Exception:
            log.exception("Falha na triagem inicial do ticket %s", canal.id)

    async def iniciar_pergunta(self, interaction: discord.Interaction) -> None:
        canal = interaction.channel
        if not isinstance(canal, discord.TextChannel):
            await interaction.response.send_message(
                view=criar_aviso("Este botão só funciona dentro de um ticket de parceria."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        ticket = _dados_ticket(canal)
        if ticket is None:
            await interaction.response.send_message(
                view=criar_aviso("Este botão só funciona dentro de um ticket de parceria."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        owner_id, status = ticket
        if status != "open":
            await interaction.response.send_message(
                view=criar_aviso("Este ticket já foi encerrado."), ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
            )
            return
        if not self._pode_atender(interaction.user, owner_id):
            await interaction.response.send_message(
                view=criar_aviso("Só quem abriu o ticket e a equipe responsável podem usar a Roxy aqui."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await interaction.response.send_modal(PerguntaRoxyModal(self))

    async def responder_pergunta(self, interaction: discord.Interaction, pergunta: str) -> None:
        canal = interaction.channel
        if not isinstance(canal, discord.TextChannel):
            await interaction.response.send_message(
                view=criar_aviso("Este atendimento não está em um canal de parceria."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        ticket = _dados_ticket(canal)
        if ticket is None or ticket[1] != "open" or not self._pode_atender(interaction.user, ticket[0]):
            await interaction.response.send_message(
                view=criar_aviso("Este ticket está fechado ou você não tem acesso ao atendimento."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        chave = (canal.guild.id, interaction.user.id)
        agora = asyncio.get_running_loop().time()
        espera = COOLDOWN_AJUDA - (agora - self._ultimas_perguntas.get(chave, 0.0))
        if espera > 0:
            await interaction.response.send_message(
                view=criar_aviso(f"Espera mais **{espera:.0f}s** para pedir outra resposta à Roxy."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        self._ultimas_perguntas[chave] = agora
        await interaction.response.defer(thinking=True)
        texto = await self.conversa.assistir_parceria(
            canal.guild.id,
            interaction.user.id,
            acao="pergunta",
            dados={"pergunta": pergunta},
        )
        if not texto:
            texto = "Não consegui responder agora. A equipe pode continuar o atendimento por aqui."
        if _dados_ticket(canal) != (ticket[0], "open"):
            await interaction.followup.send(
                view=criar_aviso("Este ticket foi encerrado enquanto eu preparava a resposta."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await interaction.followup.send(
            view=_cartao_roxy(texto),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def encerrar_ticket(self, interaction: discord.Interaction) -> None:
        canal = interaction.channel
        if not isinstance(canal, discord.TextChannel):
            await interaction.response.send_message(
                view=criar_aviso("Não encontrei o canal deste ticket."), ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
            )
            return
        ticket = _dados_ticket(canal)
        if ticket is None:
            await interaction.response.send_message(
                view=criar_aviso("Este não é um ticket de parceria da Roxy."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        owner_id, status = ticket
        if status != "open":
            await interaction.response.send_message(
                view=criar_aviso("Este atendimento já está encerrado."), ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
            )
            return
        if not self._pode_atender(interaction.user, owner_id):
            await interaction.response.send_message(
                view=criar_aviso("Só quem abriu o ticket e a equipe responsável podem encerrá-lo."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        membro = canal.guild.get_member(owner_id)
        await interaction.response.defer(ephemeral=True, thinking=True)
        anterior = canal.overwrites_for(membro) if membro is not None else None
        try:
            if membro is not None:
                await canal.set_permissions(
                    membro,
                    view_channel=True,
                    send_messages=False,
                    reason=f"Ticket de parceria encerrado por {interaction.user.id}",
                )
            await canal.edit(
                name=f"fechado-{canal.name}"[:95],
                topic=_topico(owner_id, "closed"),
                reason=f"Ticket de parceria encerrado por {interaction.user.id}",
            )
        except discord.Forbidden:
            if membro is not None and anterior is not None:
                try:
                    await canal.set_permissions(membro, overwrite=anterior)
                except discord.HTTPException:
                    log.exception("Não consegui restaurar a permissão do solicitante no canal %s", canal.id)
            log.exception("Sem permissão para encerrar o ticket %s", canal.id)
            await interaction.followup.send(
                view=criar_aviso("Não consegui encerrar este ticket. Confira se a Roxy tem **Gerenciar canais**."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        except discord.HTTPException:
            log.exception("Falha ao encerrar o ticket %s", canal.id)
            if membro is not None and anterior is not None:
                try:
                    await canal.set_permissions(membro, overwrite=anterior)
                except discord.HTTPException:
                    log.exception("Não consegui restaurar a permissão do solicitante no canal %s", canal.id)
            await interaction.followup.send(
                view=criar_aviso("O Discord não concluiu o encerramento. Tente novamente em instantes."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        try:
            await interaction.message.edit(view=TicketEncerradoView(), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Ticket %s foi encerrado, mas o cartão de controles não atualizou.", canal.id)
        await canal.send(
            view=criar_aviso(f"O atendimento foi encerrado por **{discord.utils.escape_markdown(interaction.user.display_name)}**."),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        await interaction.followup.send(
            view=criar_aviso(f"Ticket encerrado: {canal.mention}. O histórico continua visível para a equipe."),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    def _pode_atender(self, pessoa: discord.User | discord.Member, owner_id: int) -> bool:
        if pessoa.id == owner_id:
            return True
        if not isinstance(pessoa, discord.Member):
            return False
        permissoes = pessoa.guild_permissions
        return pessoa.id == pessoa.guild.owner_id or any(
            (permissoes.administrator, permissoes.manage_channels, permissoes.manage_guild, permissoes.manage_messages)
        )


async def setup(bot: commands.Bot) -> None:
    """Compatibilidade com carregamento por extensão, se usado fora de main.py."""
    conversa = bot.get_cog("Conversa")
    database = getattr(bot, "database", None)
    if conversa is None or database is None:
        raise RuntimeError("O cog de parcerias precisa do banco e do cog Conversa carregados antes dele.")
    await bot.add_cog(Parcerias(bot, database, conversa))
