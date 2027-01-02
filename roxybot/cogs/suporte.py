"""Central de Suporte do Connect Club. Cada solicitação usa um canal privado."""

import asyncio
import contextlib
import logging
import math
import time
from functools import wraps
from weakref import WeakValueDictionary

import discord
from discord.ext import commands
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..database import Database
from ..equipe import CANAL_SUPORTE_ID, CHEFES
from ..models import Atendimento, CentralSuporte
from ..suporte import cartoes as ui
from ..suporte import mensagens as m
from ..suporte.banco import BancoSuporte
from ..textos import Editavel
from ..utils.componentes import criar_aviso, dizer, responder
from ..utils.transcricao import transcrever

log = logging.getLogger(__name__)
SEM_MENCOES = discord.AllowedMentions.none()
INTERVALO_CHAMADA = 300
Estilo = discord.ButtonStyle


def proteger(funcao):
    """Falhas na rede ou no banco devem produzir uma resposta privada, sem expor os dados enviados."""

    @wraps(funcao)
    async def chamar(self, interaction, *args, **kwargs):
        try:
            return await funcao(self, interaction, *args, **kwargs)
        except discord.Forbidden:
            await dizer(interaction, "Me falta permissão. Confira o acesso à categoria, aos canais e aos anexos.")
        except discord.NotFound:
            await dizer(interaction, "Esse canal ou cartão não existe mais. Volte à Central de Suporte.")
        except (discord.HTTPException, SQLAlchemyError):
            log.error("Falha na central ao executar %s", funcao.__name__)
            await dizer(interaction, "Não consegui concluir essa ação. Tente novamente em instantes.")
        except ValueError as erro:
            await dizer(interaction, str(erro))

    return chamar


def _admin(membro: discord.Member) -> bool:
    return membro.id in CHEFES or membro.guild_permissions.administrator


def _configura(membro: discord.Member) -> bool:
    return _admin(membro) or membro.guild_permissions.manage_guild


def _somente_gestao(ctx: commands.Context) -> bool:
    if ctx.guild is None:
        raise commands.NoPrivateMessage
    if not _configura(ctx.author):
        raise commands.MissingPermissions(["manage_guild"])
    return True


def _equipe(membro: discord.Member, ticket: Atendimento) -> bool:
    return _admin(membro) or any(membro.get_role(id_) is not None for id_ in ticket.cargos)


def _cargos(servidor, ids):
    return [
        cargo
        for id_ in ids
        if (cargo := servidor.get_role(id_)) is not None and not cargo.is_default() and not cargo.managed
    ]


def _chefes(servidor):
    return [
        membro
        for id_ in dict.fromkeys([servidor.owner_id, *CHEFES])
        if (membro := servidor.get_member(id_)) is not None and not membro.bot
    ]


def _destinos(servidor, ticket: Atendimento, *, incluir_autor=False):
    """Jamais expande menções do formulário. Na falta de cargos, chama os responsáveis do servidor."""
    cargos = _cargos(servidor, ticket.cargos)
    pessoas = [] if cargos else [m for m in _chefes(servidor) if m.id != ticket.usuario_id]
    equipe = " ".join(p.mention for p in (cargos or pessoas)) or "Administração"
    if incluir_autor:
        pessoas.append(discord.Object(ticket.usuario_id))
    return equipe, discord.AllowedMentions(everyone=False, users=pessoas, roles=cargos, replied_user=False)


def _permissoes(servidor, autor, cargos):
    # Só o membro, os responsáveis, a equipe selecionada e o bot. Não copiar as
    # permissões da categoria pública. Administradores já têm acesso pelo Discord.
    me = servidor.me
    permissoes = me.guild_permissions
    nomes = ("view_channel", "send_messages", "read_message_history", "attach_files", "embed_links")
    falar = {nome: True for nome in nomes if getattr(permissoes, nome)}
    falar.update(view_channel=True, send_messages=True, read_message_history=True)
    gerenciar = {
        nome: True for nome in ("manage_channels", "manage_roles", "external_emojis") if getattr(permissoes, nome)
    }
    regras = {servidor.default_role: discord.PermissionOverwrite(view_channel=False)}
    for pessoa in [autor, *_chefes(servidor), *cargos]:
        regras[pessoa] = discord.PermissionOverwrite(**falar)
    regras[me] = discord.PermissionOverwrite(**falar, **gerenciar)
    return regras


def _arquivos(arquivo):
    return [discord.File(arquivo)] if arquivo.is_file() else []


def _central(servidor):
    canal = servidor.get_channel(CANAL_SUPORTE_ID)
    if isinstance(canal, discord.TextChannel):
        return canal
    return None


async def _limpar_comando(ctx):
    if ctx.channel.permissions_for(ctx.guild.me).manage_messages:
        with contextlib.suppress(discord.HTTPException):
            await ctx.message.delete()


class Suporte(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database):
        self.bot = bot
        self.banco = BancoSuporte(database)
        self.textos = database.textos
        self.canais: set[int] = set()
        self._editor = asyncio.Lock()
        self._travas = WeakValueDictionary()

    def _trava(self, *chave):
        return self._travas.setdefault(chave, asyncio.Lock())

    async def cog_load(self):
        self.canais = await self.banco.canais()
        self.bot.add_dynamic_items(ui.MenuCategoria, ui.BotaoSuporte)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(ui.MenuCategoria, ui.BotaoSuporte)

    def e_ticket(self, canal_id: int) -> bool:
        return canal_id in self.canais

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, canal):
        if canal.id in self.canais:
            await self.banco.encerrar(canal=canal.id)
            self.canais.discard(canal.id)

    @commands.Cog.listener()
    async def on_member_remove(self, membro):
        """A equipe fica sabendo, para não esperar resposta de quem já foi."""
        for canal_id in tuple(self.canais):
            ticket = await self.banco.do_canal(canal_id)
            canal = membro.guild.get_channel(canal_id)
            if ticket is None or canal is None or ticket.usuario_id != membro.id:
                continue
            with contextlib.suppress(discord.HTTPException):
                await canal.send(
                    view=criar_aviso(f"🚪 <@{membro.id}> saiu do servidor. Se não falta nada, já dá para **Fechar**."),
                    allowed_mentions=SEM_MENCOES,
                )

    # Painel público e editor ------------------------------------------------------
    async def _publicar(self, canal, config: CentralSuporte):
        # Não reutilizar uma publicação de outro sistema que esteja no mesmo canal.
        view = ui.painel(canal.guild.name, self.textos.de(canal.guild.id, ui.PAINEL))
        if config.canal_id == canal.id and config.mensagem_id:
            try:
                mensagem = canal.get_partial_message(config.mensagem_id)
                await mensagem.edit(
                    view=view, attachments=_arquivos(ui.BANNER_PAINEL), allowed_mentions=SEM_MENCOES
                )
                return
            except discord.NotFound:
                pass
        mensagem = await canal.send(view=view, files=_arquivos(ui.BANNER_PAINEL), allowed_mentions=SEM_MENCOES)
        try:
            await self.banco.configurar(canal.guild.id, canal_id=canal.id, mensagem_id=mensagem.id)
        except SQLAlchemyError:
            with contextlib.suppress(discord.HTTPException):
                await mensagem.delete()
            raise

    @commands.command(name="painel-suporte")
    @commands.guild_only()
    @commands.check(_somente_gestao)
    @commands.cooldown(1, 8, commands.BucketType.guild)
    async def publicar(self, ctx):
        """Envia ou atualiza o painel no canal de suporte do Connect Club."""
        canal = _central(ctx.guild)
        if canal is None:
            await responder(ctx, f"Confira o canal <#{CANAL_SUPORTE_ID}> e se a Roxy consegue vê-lo.")
            return
        await _limpar_comando(ctx)
        try:
            async with self._editor:
                config = await self.banco.central(ctx.guild.id)
                await self._publicar(canal, config)
        except discord.HTTPException:
            await responder(
                ctx, "Confira se tenho acesso ao canal de suporte e se posso enviar mensagens e anexos."
            )
            return
        except ValueError as erro:
            await responder(ctx, f"Revise os textos de suporte. {erro}")
            return
        if ctx.channel.id != canal.id:
            avisos = []
            if not ctx.guild.me.guild_permissions.manage_channels:
                avisos.append("Confira **Gerenciar canais** na categoria.")
            if not (ui.BANNER_PAINEL.is_file() and ui.BANNER_TICKET.is_file()):
                avisos.append("Confira os dois arquivos de suporte na pasta `assets/banners`.")
            if not config.cargos:
                avisos.append(
                    f"Para incluir atendentes, use `{ctx.clean_prefix}editar-suporte` → **Definir equipe**."
                )
            await responder(ctx, "\n".join([f"Central de Suporte atualizada em {canal.mention}.", *avisos]))

    @commands.command(name="editar-suporte")
    @commands.guild_only()
    @commands.check(_somente_gestao)
    async def editar(self, ctx):
        """Textos e equipe da central. O formulário só aparece para quem clicou."""
        if _central(ctx.guild) is None:
            await responder(ctx, "Use o editor no servidor do Connect Club.")
            return
        await _limpar_comando(ctx)
        await ctx.send(view=ui.ajustes(self), allowed_mentions=SEM_MENCOES, delete_after=600)

    @proteger
    async def configurar(self, interaction, acao):
        if not _configura(interaction.user):
            return await dizer(interaction, "Só a gestão pode editar a central.")
        if acao != "equipe":
            return await self.bot.get_cog("Editor").abrir(interaction, f"suporte_{acao}")
        config = await self.banco.central(interaction.guild.id)
        if not _admin(interaction.user):
            return await dizer(interaction, "Só a administração pode liberar acesso aos tickets.")
        view = criar_aviso(
            "Escolha até 5 cargos para os **próximos tickets**. Eles verão também denúncias e pagamentos. "
            "Limpe a seleção para manter apenas os responsáveis e administradores."
        )
        view.add_item(discord.ui.ActionRow(ui.SeletorEquipe(self, _cargos(interaction.guild, config.cargos))))
        await interaction.response.send_message(view=view, ephemeral=True, allowed_mentions=SEM_MENCOES)

    @proteger
    async def salvar_cargos(self, interaction, cargos):
        if not _admin(interaction.user):
            return await dizer(interaction, "Só a administração pode alterar os cargos de atendimento.")
        ids = [cargo.id for cargo in cargos]
        if len(ids) > 5 or len(_cargos(interaction.guild, ids)) != len(ids):
            return await dizer(interaction, "Escolha cargos da equipe. Não use @everyone nem cargos gerenciados.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self._editor:
            await self.banco.configurar(interaction.guild.id, cargos=ids)
        nomes = " ".join(c.mention for c in cargos) or "somente responsáveis e administradores"
        await dizer(interaction, f"Equipe dos próximos tickets atualizada • {nomes}.")

    def editaveis(self) -> tuple[Editavel, ...]:
        return (
            Editavel(ui.PAINEL, lambda pessoa, textos: ui.painel(pessoa.guild.name, textos), self._republicar),
            Editavel(ui.TICKET, self._ticket_de_exemplo, self._avisar_tickets),
        )

    async def _republicar(self, servidor) -> str:
        canal = _central(servidor)
        async with self._editor:
            config = await self.banco.central(servidor.id)
            if canal is None or not config.mensagem_id:
                return f"Use `{self.bot.prefixo}painel-suporte` para publicar."
            await self._publicar(canal, config)
        return f"O painel em {canal.mention} já foi atualizado."

    async def _avisar_tickets(self, servidor) -> str:
        return "Vale para os próximos tickets. Nos abertos, use **Gerenciar → Atualizar cartão**."

    @staticmethod
    def _ticket_de_exemplo(pessoa, textos):
        categoria = m.CATEGORIAS["suporte"]
        ticket = Atendimento(
            id=1, guild_id=pessoa.guild.id, usuario_id=pessoa.id, categoria="suporte", criado_em=int(time.time()), etapa="fila",
            respostas={categoria.pergunta: "Exemplo de resposta", categoria.detalhes: "Aqui entra o que a pessoa contou."},
        )
        return ui.acompanhamento(pessoa.guild.name, ticket, "a equipe", textos)

    # Abertura --------------------------------------------------------------------
    @staticmethod
    def _valido(interaction, config, painel_id):
        return (
            interaction.channel_id == CANAL_SUPORTE_ID == config.canal_id
            and painel_id == config.mensagem_id
            and painel_id is not None
        )

    @proteger
    async def escolher(self, interaction, categoria: str):
        if categoria not in m.CATEGORIAS or not interaction.guild:
            return await dizer(interaction, "Escolha uma categoria da Central de Suporte.")
        config = await self.banco.central(interaction.guild.id)
        if not self._valido(interaction, config, interaction.message.id):
            return await dizer(interaction, f"Use o painel atual em <#{CANAL_SUPORTE_ID}>.")
        atual = await self.banco.pendente(interaction.guild.id, interaction.user.id, categoria)
        if atual and atual.mensagem_id and atual.canal_id and interaction.guild.get_channel(atual.canal_id):
            return await dizer(
                interaction, f"Você já tem um ticket nessa categoria. Continue em <#{atual.canal_id}>."
            )
        await interaction.response.send_modal(ui.Pedido(self, categoria, config.mensagem_id))

    async def _existente(self, servidor, anterior):
        # Um cache vazio não prova que o canal foi apagado com a Roxy offline.
        if not anterior.canal_id:
            if time.time() - anterior.criado_em < 180:
                return "Seu ticket ainda está sendo criado. Aguarde um instante."
        else:
            canal = servidor.get_channel(anterior.canal_id)
            if canal is None:
                try:
                    canal = await servidor.fetch_channel(anterior.canal_id)
                except discord.NotFound:
                    pass
            if canal is not None:
                # O processo pode ter reiniciado entre a criação do canal e a do cartão.
                if (
                    not anterior.mensagem_id
                    and time.time() - anterior.criado_em > 180
                    and not canal.permissions_for(servidor.default_role).view_channel
                ):
                    await self._cartao(canal, anterior, inicial=True)
                return f"Seu atendimento nessa categoria já está em {canal.mention}."
        await self.banco.encerrar(numero=anterior.id)
        self.canais.discard(anterior.canal_id)
        return None

    @proteger
    async def abrir(self, interaction, categoria: str, painel_id: int, assunto: str, detalhes: str):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild, pessoa = interaction.guild, interaction.user
        if (
            categoria not in m.CATEGORIAS
            or not assunto.strip()
            or not detalhes.strip()
            or ui.tamanho(assunto) > ui.TAMANHO_CURTO
            or ui.tamanho(detalhes) > ui.TAMANHO_LONGO
        ):
            return await dizer(interaction, "Preencha os dois campos com informações válidas.")
        async with self._trava("abrir", guild.id, pessoa.id):
            config = await self.banco.central(guild.id)
            painel = _central(guild)
            if not painel or not self._valido(interaction, config, painel_id):
                return await dizer(interaction, f"Volte ao painel atual em <#{CANAL_SUPORTE_ID}>.")
            anterior = await self.banco.pendente(guild.id, pessoa.id, categoria)
            if anterior and (aviso := await self._existente(guild, anterior)):
                return await dizer(interaction, aviso)
            op = m.CATEGORIAS[categoria]
            cargos = _cargos(guild, config.cargos)
            try:
                ticket = await self.banco.reservar(
                    guild.id,
                    pessoa.id,
                    categoria,
                    [c.id for c in cargos],
                    {op.pergunta: assunto.strip(), op.detalhes: detalhes.strip()},
                )
            except IntegrityError:
                return await dizer(
                    interaction, "Já existe uma abertura em andamento nessa categoria. Volte ao menu."
                )
            canal = None
            try:
                canal = await guild.create_text_channel(
                    f"{categoria}-{ticket.id:04d}",
                    category=painel.category,
                    topic=f"Central de Suporte • {ui.protocolo(ticket)}",
                    reason=f"Atendimento privado {ui.protocolo(ticket)}",
                    overwrites=_permissoes(guild, pessoa, cargos),
                )
                if canal.permissions_for(guild.default_role).view_channel:
                    raise ValueError(
                        "Não consegui restringir o canal à equipe e ao solicitante. Avise a administração."
                    )
                self.canais.add(canal.id)
                await self.banco.vincular(ticket, canal_id=canal.id)
                await self._cartao(canal, ticket, inicial=True)
            except (discord.HTTPException, SQLAlchemyError, ValueError):
                if canal is not None:
                    try:
                        await canal.delete(reason="Abertura de suporte incompleta")
                    except discord.NotFound:
                        pass
                    except discord.HTTPException:
                        log.warning("Canal privado %s precisa de revisão da equipe", canal.id)
                        return await dizer(
                            interaction,
                            f"O canal {canal.mention} foi criado, mas o cartão falhou. Avise a equipe.",
                        )
                    self.canais.discard(canal.id)
                await self.banco.encerrar(numero=ticket.id)
                raise
        await dizer(
            interaction, f"✦  **{ui.protocolo(ticket)}**  │  Continue seu atendimento em {canal.mention}."
        )

    async def _cartao(self, canal, ticket, *, inicial=False):
        equipe, mencoes = _destinos(canal.guild, ticket, incluir_autor=inicial)
        view = ui.acompanhamento(canal.guild.name, ticket, equipe, self.textos.de(canal.guild.id, ui.TICKET))
        if ticket.mensagem_id:
            try:
                await canal.get_partial_message(ticket.mensagem_id).edit(
                    view=view,
                    attachments=_arquivos(ui.BANNER_TICKET),
                    allowed_mentions=SEM_MENCOES,
                )
                return
            except discord.NotFound:
                pass
        msg = await canal.send(
            view=view, files=_arquivos(ui.BANNER_TICKET), allowed_mentions=mencoes if inicial else SEM_MENCOES
        )
        if inicial:
            await self.banco.vincular(ticket, mensagem_id=msg.id)
        else:
            ticket.mensagem_id = msg.id

    # Atendimento -----------------------------------------------------------------
    @proteger
    async def acao(self, interaction, acao: str, numero: int):
        await interaction.response.defer(ephemeral=True, thinking=True)
        servidor, membro = interaction.guild, interaction.user
        canal = servidor.get_channel(interaction.channel_id) if servidor else None
        if not isinstance(canal, discord.TextChannel):
            return await dizer(interaction, "Use os botões dentro do ticket.")
        async with self._trava("ticket", numero), self.banco.sessoes.begin() as s:
            ticket = await s.get(Atendimento, numero, with_for_update=True)
            if not ticket or not ticket.ativo or ticket.guild_id != servidor.id or ticket.canal_id != canal.id:
                return await dizer(interaction, "Atendimento encerrado ou canal incorreto.")
            if acao in m.BOTOES and interaction.message.id != ticket.mensagem_id:
                return await dizer(interaction, "Use o cartão mais recente deste atendimento.")
            if not _equipe(membro, ticket) and not (acao == "chamar" and membro.id == ticket.usuario_id):
                return await dizer(interaction, "Esse controle é exclusivo da equipe de suporte.")
            if acao in ("fechar", "gerenciar"):
                return await self._menu(interaction, ticket, acao)
            if acao == "confirmar":
                try:
                    await canal.delete(reason=f"{ui.protocolo(ticket)} encerrado por {membro.id}")
                except discord.NotFound:
                    pass
                ticket.respostas, ticket.ativo, ticket.etapa = {}, None, "encerrado"
                self.canais.discard(canal.id)
                resposta = "Atendimento encerrado."
            elif canal.permissions_for(servidor.default_role).view_channel:
                resposta = "Este canal perdeu a privacidade. A equipe precisa corrigir as permissões."
            elif acao == "transcrever":
                return await self._transcricao(interaction, canal, ticket)
            elif acao == "chamar":
                resposta = await self._chamar(canal, ticket)
            else:
                resposta = await self._alterar(canal, membro, acao, ticket)
        await dizer(interaction, resposta)

    async def _menu(self, interaction, ticket, acao):
        if acao == "fechar":
            comandos = (
                ("confirmar", "Encerrar e apagar canal", "🔒", Estilo.danger),
                ("cancelar", "Cancelar", "↩️", Estilo.secondary),
            )
            texto = (
                f"### 🔒  Fechar {ui.protocolo(ticket)}?\n"
                "O canal e as respostas do formulário serão apagados. "
                "Para guardar uma cópia antes, use **Gerenciar → Baixar conversa**."
            )
        else:
            comandos = (
                ("aguardar", "Aguardar membro", "⏳", Estilo.secondary),
                ("retomar", "Retomar", "💬", Estilo.success),
                ("liberar", "Liberar", "↩️", Estilo.secondary),
                ("atualizar", "Atualizar cartão", "🔄", Estilo.primary),
                ("transcrever", "Baixar conversa", "📄", Estilo.secondary),
            )
            texto = (
                f"### 🛠️  Gerenciar  │  {ui.protocolo(ticket)}\n"
                "**Liberar** devolve o ticket à fila. **Atualizar cartão** aplica as mensagens atuais."
            )
        menu = ui.atalhos(self, ticket.id, comandos, texto)
        await interaction.followup.send(view=menu, ephemeral=True, allowed_mentions=SEM_MENCOES)

    async def _alterar(self, canal, membro, acao, ticket):
        if acao == "assumir":
            if ticket.responsavel_id:
                return f"Este ticket já está com <@{ticket.responsavel_id}>."
            ticket.responsavel_id, ticket.etapa = membro.id, "atendendo"
            texto = "Você assumiu este atendimento."
        elif acao == "atualizar":
            texto = "Cartão atualizado."
        elif acao in ("aguardar", "retomar", "liberar"):
            if ticket.responsavel_id is None:
                return "Use **Assumir** antes de alterar a etapa."
            if ticket.responsavel_id != membro.id and not _admin(membro):
                return "Só o responsável ou a administração pode alterar esta etapa."
            if acao == "liberar":
                ticket.responsavel_id, ticket.etapa = None, "fila"
            else:
                ticket.etapa = "aguardando" if acao == "aguardar" else "atendendo"
            texto = f"Nova etapa  │  **{m.ETAPAS[ticket.etapa]}**"
        else:
            return "Ação desconhecida."
        await self._cartao(canal, ticket)
        return texto

    async def _chamar(self, canal, ticket):
        agora = int(time.time())
        espera = ticket.ultima_chamada + INTERVALO_CHAMADA - agora
        if espera > 0:
            return f"A equipe já foi chamada. Aguarde {math.ceil(espera / 60)} min para chamar de novo."
        equipe, mencoes = _destinos(canal.guild, ticket)
        if not mencoes.roles and not mencoes.users:
            return "Nenhum contato disponível. A administração pode definir os cargos em **Editar suporte**."
        await canal.send(
            view=criar_aviso(f"🔔  {equipe}  │  Atendimento solicitado em **{ui.protocolo(ticket)}**."),
            allowed_mentions=mencoes,
        )
        ticket.ultima_chamada = agora
        if (
            mencoes.roles
            and not canal.permissions_for(canal.guild.me).mention_everyone
            and not any(c.mentionable for c in mencoes.roles)
        ):
            return "O aviso está no canal, mas o Discord não permite notificar esses cargos."
        return "Chamei a equipe aqui no canal."

    async def _transcricao(self, interaction, canal, ticket):
        nome = f"{ui.protocolo(ticket)}.txt"
        arquivo = await transcrever(canal, nome)
        view = criar_aviso("📄  Cópia privada das primeiras 1.000 mensagens. Os anexos aparecem pelo nome.")
        view.add_item(discord.ui.File(f"attachment://{nome}"))
        await interaction.followup.send(view=view, file=arquivo, ephemeral=True, allowed_mentions=SEM_MENCOES)
