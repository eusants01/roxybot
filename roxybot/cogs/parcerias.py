"""Parcerias: painel, tickets privados com a Roxy e decisão da equipe."""

import asyncio
import io
import logging
import time
from datetime import datetime

import discord
from discord.ext import commands, tasks
from sqlalchemy.exc import SQLAlchemyError

from ..database import Database
from ..equipe import CANAL_GERENCIA_ID, CANAL_PARCEIROS_ID, CANAL_PARCERIAS_SOLICITACOES_ID, CANAL_PARCERIAS_TEXTOS_ID, CHEFES
from ..equipe import CANAL_PARCERIAS_INFO_ID as CANAL_INFORMACOES_ID
from ..equipe import CANAL_PARCERIAS_PEDIR_ID as CANAL_SOLICITAR_ID
from ..ia.ferramentas import FUSO
from ..models import Divulgacao, Parceria
from ..parcerias.atendente import Atendente
from ..parcerias.cartoes import (
    BotaoParceria,
    FormularioAjuste,
    FormularioDecisao,
    FormularioParceria,
    cartao_conferir,
    cartao_encerrado,
    cartao_equipe,
    cartao_parceiro,
    cartao_ticket,
)
from ..parcerias.convites import verificar
from ..parcerias.divulgacao import (
    CONFERIR,
    DEVOLVIDA,
    PUBLICADA,
    PUBLICANDO,
    Divulgacoes,
    conferir,
    imagem_de,
    nome_do_banner,
    parece_material,
    texto_dos_arquivos,
)
from ..parcerias.propostas import (
    APROVADA,
    CAMPOS,
    ENCERRADA,
    EQUIPE,
    ETAPAS,
    RECUSADA,
    TRIAGEM,
    Propostas,
    dados_de,
    faltando,
)
from ..utils.componentes import COR_ROXY, criar_aviso, responder
from ..utils.envio import PASTA_BANNERS, buscar_canal
from ..utils.membros import simplificar
from ..utils.texto import dividir, nome_limpo, texto_da_mensagem
from .conversa import CHAMOU, Conversa

log = logging.getLogger(__name__)

BANNER = PASTA_BANNERS / "parcerias.png"

# EDIÇÃO DO PAINEL DE PARCERIAS
PAINEL_TITULO = "<a:emoji_1432:1588288343521763451> Seja parceiro do __Connect Club__"
PAINEL_SUBTITULO = "-# Apresente sua comunidade e vamos construir algo bom para os dois lados."
# Cada bloco vira uma seção, separada por uma linha.
PAINEL_BLOCOS = (
    f"<#{CANAL_INFORMACOES_ID}>\n"
    " <a:lucidanimed:1588288345748938935> **Divulgação mútua** entre as comunidades.\n"
    " <a:lucidanimed:1588288345748938935> Reconhecimento como **servidor parceiro**.\n"
    " <a:lucidanimed:1588288345748938935> **Projetos e eventos** em conjunto.",
    "**Como solicitar**\n"
    " <a:lucidanimed:1588288345748938935> Leia os **requisitos** no canal acima.\n"
    " <a:lucidanimed:1588288345748938935> Toque no botão e conte **sua proposta**.\n"
    " <a:lucidanimed:1588288345748938935> Converse com a **Roxy** em um canal só seu.",
)
PAINEL_BOTAO_TEXTO = "Solicitar"
PAINEL_BOTAO_EMOJI = "<a:handwave:1588009593319981056>"
PAINEL_COR = COR_ROXY

# Espera para juntar mensagens seguidas antes de responder.
JUNTAR = 2.5
# Depois disto, só a equipe continua: evita que um ticket consuma o orçamento do dia.
MAX_RESPOSTAS = 40
# Sobra para cuidar da divulgação, mesmo se a triagem foi longa.
RESPOSTAS_DIVULGACAO = 15
HISTORICO = 40
MAX_IMAGENS = 2
INFORMACOES_VALEM = 10 * 60

HORA = 3600
LEMBRAR_VISITANTE = 24 * HORA
ENCERRAR_PARADO = 72 * HORA
COBRAR_EQUIPE = 24 * HORA

# O que já foi avisado, na coluna `avisos`. Volta a zero quando o visitante escreve, menos se ele espera a equipe.
VISITANTE_LEMBRADO, EQUIPE_CHAMADA, EQUIPE_EM_DIA = 1, 2, 3

SEM_MENCOES = discord.AllowedMentions.none()


def painel(imagem_url: str | None) -> discord.ui.LayoutView:
    """Mesmo desenho do painel de vantagens: banner, título curto e seções separadas."""
    cartao = discord.ui.Container(accent_color=PAINEL_COR)
    if imagem_url:
        banner = discord.MediaGalleryItem(imagem_url, description="Connect Club — solicite uma parceria")
        cartao.add_item(discord.ui.MediaGallery(banner))
    cartao.add_item(discord.ui.TextDisplay(f"## {PAINEL_TITULO}\n{PAINEL_SUBTITULO}"))
    for bloco in PAINEL_BLOCOS:
        cartao.add_item(discord.ui.Separator())
        cartao.add_item(discord.ui.TextDisplay(bloco))
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(discord.ui.ActionRow(BotaoParceria("abrir", rotulo=PAINEL_BOTAO_TEXTO, icone=PAINEL_BOTAO_EMOJI)))
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def e_equipe(pessoa: discord.abc.User) -> bool:
    """Quem atende e decide: os chefes e quem tem permissão de gestão no servidor."""
    if pessoa.id in CHEFES:
        return True
    return isinstance(pessoa, discord.Member) and _gerencia(pessoa.guild_permissions)


def _gerencia(permissoes: discord.Permissions) -> bool:
    return permissoes.administrator or permissoes.manage_guild or permissoes.manage_channels or permissoes.manage_messages


class Parcerias(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database, conversa: Conversa) -> None:
        self.bot = bot
        self.database = database
        self.propostas = Propostas(database)
        self.divulgacoes = Divulgacoes(database)
        self.atendente = Atendente(conversa.cerebro, conversa.memoria, conversa.orcamento)
        # Canais com ticket aberto, para não consultar o banco a cada mensagem do servidor.
        self.tickets: set[int] = set()
        self._abrindo = asyncio.Lock()
        self._filas: dict[int, list[float]] = {}
        self._cartoes: dict[int, asyncio.Lock] = {}
        self._tarefas: set[asyncio.Task] = set()
        self._informacoes = (0.0, "")
        self._publicacao = asyncio.Lock()

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(BotaoParceria)
        self.tickets = {parceria.channel_id for parceria in await self.propostas.abertas()}
        self.rotina.start()

    async def cog_unload(self) -> None:
        self.rotina.cancel()
        self.bot.remove_dynamic_items(BotaoParceria)
        for tarefa in tuple(self._tarefas):
            tarefa.cancel()
        await asyncio.gather(*self._tarefas, return_exceptions=True)

    def _em_segundo_plano(self, trabalho) -> None:
        tarefa = asyncio.create_task(trabalho)
        self._tarefas.add(tarefa)
        tarefa.add_done_callback(self._tarefas.discard)
        tarefa.add_done_callback(_registrar_falha)

    # Painel ----------------------------------------------------------------------
    @commands.command(name="painel-parcerias")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def painel_parcerias(self, ctx: commands.Context) -> None:
        """Envia o painel ao canal de solicitação ou atualiza o que já está lá."""
        canal = await buscar_canal(ctx.guild, CANAL_SOLICITAR_ID)
        if canal is None:
            await responder(ctx, f"Não consegui abrir <#{CANAL_SOLICITAR_ID}>. Confira se eu vejo esse canal.")
            return
        # Sem o arquivo, o painel sai só com o texto: o atendimento não pode parar por causa de uma imagem.
        tem_banner = BANNER.is_file()
        if not tem_banner:
            log.error("Banner de parceria não encontrado: %s", BANNER)
        view = painel(f"attachment://{BANNER.name}" if tem_banner else None)
        arquivos = [discord.File(BANNER)] if tem_banner else []
        try:
            salvo, mensagem = await self.database.get_panel_message_id(canal.id), None
            if salvo is not None:
                try:
                    mensagem = await canal.fetch_message(salvo)
                    await mensagem.edit(attachments=arquivos, view=view, allowed_mentions=SEM_MENCOES)
                except discord.NotFound:
                    mensagem = None
            if mensagem is None:
                mensagem = await canal.send(view=view, files=arquivos, allowed_mentions=SEM_MENCOES)
        except discord.HTTPException:
            log.exception("Falha ao publicar o painel de parcerias")
            await responder(
                ctx,
                f"Não consegui publicar em <#{CANAL_SOLICITAR_ID}>. Preciso de **Ver canal**, **Enviar mensagens**, "
                "**Anexar arquivos** e **Ver histórico**.",
            )
            return
        await self.database.save_panel_message_id(canal.id, mensagem.id)
        texto = f"Painel de parcerias publicado em <#{CANAL_SOLICITAR_ID}>."
        if not tem_banner:
            texto += (
                "\n⚠️ Foi sem o banner: `assets/banners/parcerias.png` não veio no deploy. Rode `git add -A`, faça o commit "
                "e o push, e use este comando de novo."
            )
        for canal_id in (CANAL_PARCERIAS_SOLICITACOES_ID, CANAL_PARCERIAS_TEXTOS_ID, CANAL_PARCEIROS_ID):
            destino = await buscar_canal(ctx.guild, canal_id)
            la = destino.permissions_for(ctx.guild.me) if destino is not None else discord.Permissions.none()
            if not (la.view_channel and la.send_messages and la.attach_files):
                texto += f"\n⚠️ Em <#{canal_id}>, preciso de **Ver canal**, **Enviar mensagens** e **Anexar arquivos**."
            elif canal_id != CANAL_PARCEIROS_ID and destino.permissions_for(ctx.guild.default_role).view_channel:
                texto += f"\n⚠️ Todo mundo vê <#{canal_id}>, e lá eu conto o que achei de cada proposta. Deixe só para a equipe."
        minhas = ctx.guild.me.guild_permissions
        if not minhas.manage_channels:
            texto += "\n⚠️ Me falta **Gerenciar canais**: sem ela, não consigo abrir os tickets."
        if not minhas.external_emojis:
            texto += "\n⚠️ Me falta **Usar emojis externos** no cargo: sem ela, os emojis podem não aparecer nos tickets."
        if not minhas.manage_roles:
            texto += "\n⚠️ Me falta **Gerenciar cargos**: sem ela, a pessoa continua escrevendo no ticket encerrado."
        await responder(ctx, texto)

    # Botões ----------------------------------------------------------------------
    async def apertou(self, interaction: discord.Interaction, acao: str, id_: int) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        if acao == "abrir":
            await self._mostrar_formulario(interaction)
            return
        if acao in ("publicar", "devolver"):
            await self._liberar_divulgacao(interaction, acao, id_)
            return
        parceria = await self.propostas.buscar(id_)
        if parceria is None or parceria.guild_id != interaction.guild.id:
            await _dizer(interaction, "Não encontrei essa proposta.")
            return
        equipe = e_equipe(interaction.user)
        if not equipe and (interaction.user.id != parceria.user_id or acao not in ("chamar", "encerrar")):
            await _dizer(interaction, "Esse botão é da equipe do Connect Club.")
            return
        if acao == "apagar":
            await self._apagar(interaction, parceria)
        elif not parceria.aberta:
            await _dizer(interaction, "Esse atendimento já foi encerrado.")
        elif acao == "chamar":
            await interaction.response.defer(ephemeral=True, thinking=True)
            await _dizer(interaction, await self._chamar_equipe(parceria, "A pessoa pediu para falar com a equipe."))
        elif acao == "assumir":
            await interaction.response.defer(ephemeral=True, thinking=True)
            await self._assumir(parceria, interaction.user)
            await _dizer(interaction, f"É com você: <#{parceria.channel_id}>. Lá, eu só falo se me chamarem pelo nome.")
        elif acao == "encerrar":
            await interaction.response.defer(ephemeral=True, thinking=True)
            fechou = await self.encerrar(parceria, f"Encerrado por {interaction.user.mention}.")
            await _dizer(interaction, "Atendimento encerrado." if fechou else "Esse atendimento já foi encerrado.")
        elif parceria.etapa == APROVADA:
            await _dizer(interaction, "Essa parceria já foi aprovada.")
        elif parceria.user_id == interaction.user.id and interaction.user.id not in CHEFES:
            await _dizer(interaction, "Você não pode decidir a própria proposta.")
        else:
            await interaction.response.send_modal(FormularioDecisao(self, id_, acao == "aprovar"))

    async def _mostrar_formulario(self, interaction: discord.Interaction) -> None:
        aberta = await self.propostas.da_pessoa(interaction.guild.id, interaction.user.id)
        if aberta is not None and interaction.guild.get_channel(aberta.channel_id) is not None:
            await _dizer(interaction, f"Você já tem um atendimento aberto: <#{aberta.channel_id}>")
            return
        if aberta is not None:
            # O canal foi apagado à mão enquanto a Roxy estava fora do ar.
            await self.propostas.avancar(aberta.id, (TRIAGEM, EQUIPE), etapa=ENCERRADA)
            await self.propostas.fechar(aberta.id)
        await interaction.response.send_modal(FormularioParceria(self))

    # Abertura --------------------------------------------------------------------
    async def abrir_ticket(self, interaction: discord.Interaction, dados: dict[str, str]) -> None:
        servidor, membro = interaction.guild, interaction.user
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self._abrindo:
            if aberta := await self.propostas.da_pessoa(servidor.id, membro.id):
                await _dizer(interaction, f"Você já tem um atendimento aberto: <#{aberta.channel_id}>")
                return
            canal = None
            try:
                canal = await servidor.create_text_channel(
                    f"parceria-{_nome_de_canal(dados['comunidade'])}",
                    category=getattr(interaction.channel, "category", None),
                    overwrites=_permissoes(servidor, membro),
                    topic=f"Proposta de parceria de {membro.name}",
                    reason=f"Proposta de parceria de {membro.id}",
                )
                parceria = await self.propostas.abrir(servidor.id, canal.id, membro.id, dados)
                await self._liberar_emojis(canal)
                com_banner = BANNER.is_file() and canal.permissions_for(servidor.me).attach_files
                await canal.send(
                    view=cartao_ticket(parceria, f"attachment://{BANNER.name}" if com_banner else None),
                    files=[discord.File(BANNER)] if com_banner else [],
                    allowed_mentions=discord.AllowedMentions(users=[membro]),
                )
            except (discord.HTTPException, SQLAlchemyError) as erro:
                log.exception("Falha ao abrir o ticket de parceria de %s", membro.id)
                if canal is not None:
                    await self._desfazer(canal)
                motivo = (
                    "A equipe precisa me dar **Gerenciar canais** na categoria do painel."
                    if isinstance(erro, discord.Forbidden)
                    else "Algo falhou do meu lado. Tente de novo em instantes."
                )
                await _dizer(interaction, f"Não consegui abrir o seu ticket. {motivo}")
                return
            self.tickets.add(canal.id)
        await _dizer(interaction, f"Seu atendimento começou: {canal.mention}. A Roxy já está indo para lá.")
        self._em_segundo_plano(self._comecar(servidor, canal, parceria.id))

    async def _liberar_emojis(self, canal: discord.TextChannel) -> None:
        """Sem "Usar emojis externos" neste canal, o Discord mostra só o nome dos emojis da Roxy."""
        eu = canal.guild.me
        if canal.permissions_for(eu).external_emojis:
            return
        regras = canal.overwrites_for(eu)
        regras.update(external_emojis=True)
        try:
            await canal.set_permissions(eu, overwrite=regras)
        except discord.HTTPException:
            log.warning("Falta **Usar emojis externos** no cargo da Roxy: os emojis não vão aparecer nos tickets.")

    async def _desfazer(self, canal: discord.TextChannel) -> None:
        try:
            await canal.delete(reason="A abertura do ticket não pôde ser concluída")
            if parceria := await self.propostas.do_canal(canal.id):
                await self.propostas.atualizar(parceria.id, etapa=ENCERRADA, aberta=False)
        except (discord.HTTPException, SQLAlchemyError):
            log.exception("Não consegui desfazer o ticket incompleto %s", canal.id)

    async def _comecar(self, servidor: discord.Guild, canal: discord.TextChannel, id_: int) -> None:
        """Confere o convite, avisa a equipe e dá o primeiro oi."""
        # Com a fila reservada, quem escrever durante o primeiro oi é respondido logo depois, e não ao mesmo tempo.
        fila = self._filas[canal.id] = []
        try:
            async with canal.typing():
                pedir = await self._conferir(servidor, id_)
            await self._atualizar_cartao(servidor, id_)
            await self._falar(canal, id_, pedir=pedir)
            await self._responder_fila(canal, id_, fila)
        finally:
            del self._filas[canal.id]

    async def _conferir(self, servidor: discord.Guild, id_: int) -> str:
        dados = dados_de(await self.propostas.buscar(id_))
        achado = await verificar(self.bot, servidor, dados["link"], dados.get("porte", ""))
        await self.propostas.atualizar(id_, verificacao=achado.texto(), convite_servidor=achado.servidor)
        return achado.pedir

    # Conversa no ticket ----------------------------------------------------------
    def e_ticket(self, canal_id: int) -> bool:
        return canal_id in self.tickets

    @commands.Cog.listener()
    async def on_message(self, mensagem: discord.Message) -> None:
        if mensagem.channel.id not in self.tickets or mensagem.author.bot or mensagem.guild is None:
            return
        if (await self.bot.get_context(mensagem)).valid:
            return
        parceria = await self.propostas.do_canal(mensagem.channel.id)
        if parceria is None:
            return
        chamou = self.bot.user in mensagem.mentions or CHAMOU.search(mensagem.content) is not None
        visitante = mensagem.author.id == parceria.user_id
        if visitante:
            # Quem pediu uma pessoa continua esperando por ela, mesmo que siga escrevendo.
            avisos = EQUIPE_CHAMADA if parceria.avisos == EQUIPE_CHAMADA else 0
            await self.propostas.atualizar(parceria.id, ativo_em=int(time.time()), avisos=avisos)
        elif e_equipe(mensagem.author) and not chamou:
            # A equipe respondeu: agora a vez é do visitante, e ninguém precisa ser cobrado.
            await self.propostas.atualizar(parceria.id, ativo_em=int(time.time()), avisos=EQUIPE_EM_DIA)
            if not parceria.assumida_por:
                # Alguém começou a atender: a Roxy sai de cena sem precisar de botão.
                await self._assumir(parceria, mensagem.author)
            return
        # A divulgação é com ela, mesmo que alguém da equipe esteja atendendo.
        divulgacao = visitante and parceria.etapa == APROVADA and parece_material(mensagem)
        if not chamou and not divulgacao and (not visitante or parceria.assumida_por):
            return
        await self._enfileirar(mensagem.channel, parceria.id)

    async def _enfileirar(self, canal: discord.TextChannel, id_: int) -> None:
        """Responde ao que há de novo no ticket, uma resposta por vez."""
        if canal.id in self._filas:
            self._filas[canal.id].append(time.monotonic())
            return
        fila = self._filas[canal.id] = [time.monotonic()]
        try:
            await self._responder_fila(canal, id_, fila)
        finally:
            del self._filas[canal.id]

    async def _responder_fila(self, canal: discord.TextChannel, id_: int, fila: list[float]) -> None:
        while fila:
            # Espera a pessoa terminar de digitar em partes.
            quantas = 0
            while quantas != len(fila):
                quantas = len(fila)
                await asyncio.sleep(JUNTAR)
            fila.clear()
            await self._falar(canal, id_)

    async def _retomar(self, parceria: Parceria) -> None:
        """Depois de um deploy, responde a quem escreveu enquanto a Roxy estava fora do ar."""
        canal = self.bot.get_channel(parceria.channel_id)
        if canal is None or parceria.assumida_por or canal.id in self._filas:
            return
        if parceria.respostas == 0:
            await self._comecar(canal.guild, canal, parceria.id)
            return
        async for ultima in canal.history(limit=1):
            if ultima.author.id == parceria.user_id:
                await self._enfileirar(canal, parceria.id)

    async def _falar(self, canal: discord.TextChannel, id_: int, *, pedir: str = "") -> None:
        parceria = await self.propostas.buscar(id_)
        if not parceria.aberta or parceria.respostas >= MAX_RESPOSTAS:
            return
        await self.propostas.atualizar(id_, respostas=Parceria.respostas + 1)
        mudou: set[str] = set()
        conversa, numeradas = await self._historico(canal, parceria)

        async def executar(nome: str, argumentos: dict) -> str:
            mudou.add(nome)
            if nome == "enviar_divulgacao":
                return await self._receber_divulgacao(canal.guild, id_, argumentos, numeradas)
            return await self._executar(canal.guild, id_, nome, argumentos)

        async with canal.typing():
            texto = await self.atendente.responder(
                servidor=canal.guild.id,
                pessoa=parceria.user_id,
                informacoes=await self._ler_informacoes(canal.guild),
                nota=self._nota(parceria, pedir, await self._situacao_divulgacao(parceria)),
                conversa=conversa,
                executar=executar,
            )
        agora = await self.propostas.buscar(id_)
        if not agora.aberta:
            # Publicou e fechou, ou alguém encerrou enquanto ela escrevia.
            return
        if texto is None:
            await self._sem_ia(canal, parceria)
            return
        if parceria.respostas + 1 == MAX_RESPOSTAS:
            texto += "\n-# Daqui em diante, a equipe continua com você."
            await self._chamar_equipe(parceria, "A conversa com a Roxy ficou longa demais.")
        if agora.assumida_por == parceria.assumida_por:
            await self._enviar(canal, texto)
        if mudou & {"anotar", "concluir_triagem"}:
            await self._atualizar_cartao(canal.guild, id_)
        if "concluir_triagem" in mudou and parceria.etapa == TRIAGEM:
            await self._escrever_leitura(canal.guild, id_)

    async def _enviar(self, canal: discord.TextChannel, texto: str) -> None:
        for parte in dividir(texto):
            await canal.send(
                view=discord.ui.LayoutView(timeout=None).add_item(discord.ui.TextDisplay(parte)), allowed_mentions=SEM_MENCOES
            )

    async def _sem_ia(self, canal: discord.TextChannel, parceria: Parceria) -> None:
        """IA desligada, sem saldo ou fora do ar: o atendimento segue com pessoas, e o aviso sai uma vez só."""
        if parceria.etapa == APROVADA:
            if parceria.avisos != EQUIPE_CHAMADA:
                await canal.send(
                    view=criar_aviso("Agora falta a divulgação: mande por aqui o texto do seu servidor e, se quiser, um banner.")
                )
                await self._chamar_equipe(parceria, "Estou sem IA para cuidar da divulgação. Podem publicar por mim?")
            return
        if not await self.propostas.avancar(parceria.id, (TRIAGEM,), etapa=EQUIPE):
            return
        await canal.send(
            view=criar_aviso("Sua proposta já está com a equipe, que vai responder por aqui. Se quiser, adiante mais detalhes.")
        )
        await self._atualizar_cartao(canal.guild, parceria.id)
        await self._avisar_equipe(canal.guild, f"🤝 A parceria #{parceria.id} precisa de vocês, estou sem IA: <#{canal.id}>")

    def _nota(self, parceria: Parceria, pedir: str, divulgacao: str) -> str:
        """Situação da proposta, conferida pelo código."""
        dados = dados_de(parceria)
        linhas = [f"Agora: {datetime.now(FUSO):%d/%m/%Y, %H:%M} (Brasília).", f"Etapa: {ETAPAS[parceria.etapa]}."]
        linhas += [f"{campo}: {dados[campo]}" for campo in CAMPOS if dados.get(campo)]
        linhas.append("Ainda falta: " + (", ".join(faltando(dados)) or "nada"))
        if parceria.verificacao:
            linhas.append(f"Conferência do convite (interna, não conte):\n{parceria.verificacao}")
        if pedir:
            linhas.append(f"Sobre o convite: {pedir}.")
        if parceria.assumida_por:
            linhas.append("Uma pessoa da equipe está atendendo. Responda só ao que te pediram, sem conduzir a conversa.")
        if divulgacao:
            linhas.append(f"Divulgação: {divulgacao}. Cuidar dela é com você, mesmo que a equipe esteja no ticket.")
        if parceria.respostas == 0:
            linhas.append(
                "É a sua primeira mensagem. Cumprimente, mostre em uma frase que entendeu a proposta e faça a pergunta mais útil."
            )
        return "NOTA TÉCNICA DO SISTEMA\n" + "\n".join(linhas)

    async def _historico(
        self, canal: discord.TextChannel, parceria: Parceria
    ) -> tuple[list[dict], dict[int, discord.Message]]:
        """A conversa do ticket, dizendo quem é quem, e as mensagens pelo número que a Roxy vê."""
        mensagens = [mensagem async for mensagem in canal.history(limit=HISTORICO)][::-1]
        # Na triagem, cada imagem é vista uma vez e o texto antigo vai cortado: reenviar tudo a cada resposta custa caro.
        # Na divulgação, ela precisa do texto inteiro e do banner à mão.
        inteiro = parceria.etapa == APROVADA
        vistas = max((mensagem.id for mensagem in mensagens if mensagem.author == self.bot.user), default=0)
        com_imagem = [
            mensagem.id
            for mensagem in mensagens
            if not mensagem.author.bot and imagem_de(mensagem) and (inteiro or mensagem.id > vistas)
        ][-MAX_IMAGENS:]
        falas, numeradas = [], {}
        for numero, mensagem in enumerate(mensagens, 1):
            texto = texto_da_mensagem(mensagem)[: 2000 if inteiro else 900]
            if mensagem.author == self.bot.user:
                if texto:
                    falas.append({"role": "assistant", "content": texto})
                continue
            if mensagem.author.id == parceria.user_id:
                quem = "Visitante"
            elif e_equipe(mensagem.author):
                quem = "Equipe"
            else:
                continue
            if arquivo := await texto_dos_arquivos(mensagem):
                texto += f"\n[Arquivo de texto]\n{arquivo[: 4000 if inteiro else 900]}"
            texto += "".join(f"\n[Anexo: {anexo.filename}]" for anexo in mensagem.attachments)
            if not texto.strip():
                continue
            numeradas[numero] = mensagem
            fala = f"[M{numero}] [{quem}] {nome_limpo(mensagem.author)}: {texto}"
            if mensagem.id in com_imagem:
                fala = [
                    {"type": "input_text", "text": fala},
                    {"type": "input_image", "image_url": imagem_de(mensagem).url, "detail": "low"},
                ]
            falas.append({"role": "user", "content": fala})
        return falas, numeradas

    async def _ler_informacoes(self, servidor: discord.Guild) -> str:
        """Benefícios e requisitos direto do canal oficial: mudou lá, ela já sabe."""
        quando, texto = self._informacoes
        if quando and time.monotonic() - quando < INFORMACOES_VALEM:
            return texto
        canal = await buscar_canal(servidor, CANAL_INFORMACOES_ID)
        if canal is not None:
            try:
                partes = [texto_da_mensagem(mensagem) async for mensagem in canal.history(limit=15)]
                texto = "\n\n".join(filter(None, reversed(partes)))[:6000]
            except discord.HTTPException:
                log.warning("Não consegui ler o canal de informações de parceria; usando o texto padrão.")
        self._informacoes = (time.monotonic(), texto)
        return texto

    # Ferramentas da Roxy ---------------------------------------------------------
    async def _executar(self, servidor: discord.Guild, id_: int, nome: str, argumentos: dict) -> str:
        parceria = await self.propostas.buscar(id_)
        if nome == "anotar":
            campo, valor = argumentos.get("campo"), " ".join(str(argumentos.get("valor", "")).split())[:300]
            if campo not in CAMPOS or not valor:
                return "Não anotado: campo ou valor inválido."
            dados = await self.propostas.anotar(id_, campo, valor)
            resposta = "Anotado. Ainda falta: " + (", ".join(faltando(dados)) or "nada")
            if campo == "link":
                pedir = await self._conferir(servidor, id_)
                resposta += f". Convite conferido: {pedir or 'funciona e não expira'}"
            return resposta
        if nome == "concluir_triagem":
            if pendencias := " ".join(str(argumentos.get("pendencias", "")).split())[:250]:
                await self.propostas.anotar(id_, "observacao", f"Pendências: {pendencias}")
            if not await self.propostas.avancar(id_, (TRIAGEM,), etapa=EQUIPE):
                return "A triagem já estava concluída."
            comunidade = dados_de(parceria)["comunidade"][:80]
            await self._avisar_equipe(
                servidor, f"🤝 Parceria #{id_} pronta para decisão: **{discord.utils.escape_markdown(comunidade)}** em <#{parceria.channel_id}>"
            )
            return "Entregue à equipe. Avise a pessoa que a resposta vem por este ticket, sem prometer prazo."
        if nome == "chamar_equipe":
            return await self._chamar_equipe(parceria, str(argumentos.get("motivo", ""))[:200])
        return "Essa ferramenta não existe."

    async def _escrever_leitura(self, servidor: discord.Guild, id_: int) -> None:
        parceria = await self.propostas.buscar(id_)
        anteriores = [f"#{antiga.id} {antiga.etapa}" for antiga in await self.propostas.anteriores(parceria)]
        leitura = await self.atendente.ler(servidor.id, dados_de(parceria), parceria.verificacao, anteriores)
        if leitura:
            await self.propostas.atualizar(id_, dossie=leitura)
            await self._atualizar_cartao(servidor, id_)

    # Divulgação ------------------------------------------------------------------
    async def _situacao_divulgacao(self, parceria: Parceria) -> str:
        """Vazia antes da aprovação."""
        if parceria.etapa != APROVADA:
            return ""
        atual = await self.divulgacoes.atual(parceria.id)
        if atual is None:
            return "falta o texto, pedido no ticket"
        if atual.situacao == CONFERIR:
            return "esperando a equipe liberar" + (f" em {_link(parceria.guild_id, atual)}" if atual.mensagem_id else "")
        return f"publicada em {_link(parceria.guild_id, atual)}"

    async def _receber_divulgacao(
        self, servidor: discord.Guild, id_: int, argumentos: dict, numeradas: dict[int, discord.Message]
    ) -> str:
        """Confere o que a Roxy separou e leva para a equipe publicar ou pedir ajuste."""
        parceria = await self.propostas.buscar(id_)
        if parceria.etapa != APROVADA or not parceria.aberta:
            return "Não enviado: a equipe ainda não aprovou esta parceria."
        mensagens = [numeradas.get(numero) for numero in argumentos.get("mensagens") or []]
        if not mensagens or None in mensagens:
            return "Não enviado: aponte os números [M...] das mensagens com o texto."
        banner = origem = None
        if argumentos.get("banner") is not None:
            origem = numeradas.get(argumentos["banner"])
            banner = imagem_de(origem) if origem else None
            if banner is None:
                return "Não enviado: essa mensagem não tem imagem que eu consiga usar. Peça em PNG, JPG, WEBP ou GIF."
        achado = await conferir(
            self.bot, servidor, self.atendente, parceria, mensagens, banner,
            str(argumentos.get("comeca_com", "")), str(argumentos.get("termina_com", "")),
        )
        if achado.pedir:
            return f"Não enviado: {achado.pedir}."
        atual = await self.divulgacoes.atual(id_)
        if atual and (atual.texto, atual.banner_anexo) == (achado.texto, banner.id if banner else None):
            return "Esta mesma versão já foi recebida antes. Nada mudou."
        nova = await self.divulgacoes.guardar(id_, achado, origem.id if origem else None)
        if atual is not None:
            aviso = f"🔁 Chegou uma versão mais nova da parceria #{id_}. Esta não vale mais."
            await self._trocar_previa(servidor, atual.canal_id, atual.mensagem_id, aviso)
        await self._pedir_liberacao(servidor, parceria, nova, achado.alertas, banner)
        return "Entregue à equipe. Ela confere e publica, e o aviso com o link chega neste ticket."

    async def _publicar(
        self, servidor: discord.Guild, parceria: Parceria, divulgacao: Divulgacao, banner: discord.Attachment | None
    ) -> bool:
        """Publica no canal de parceiros, avisa no ticket e encerra o atendimento."""
        async with self._publicacao:
            try:
                canal = await buscar_canal(servidor, CANAL_PARCEIROS_ID)
                if canal is None:
                    raise LookupError("canal de parceiros inacessível")
                view = cartao_parceiro(parceria, divulgacao, f"attachment://{nome_do_banner(banner)}" if banner else None)
                arquivos = [await banner.to_file(filename=nome_do_banner(banner))] if banner else []
                publicada = await canal.send(view=view, files=arquivos, allowed_mentions=SEM_MENCOES)
            except (discord.HTTPException, LookupError):
                log.exception("Não consegui publicar a parceria %s", parceria.id)
                await self.divulgacoes.mudar(divulgacao.id, PUBLICANDO, situacao=CONFERIR)
                return False
            divulgacao.canal_id, divulgacao.mensagem_id = canal.id, publicada.id
            await self.divulgacoes.mudar(
                divulgacao.id, PUBLICANDO, situacao=PUBLICADA, canal_id=canal.id, mensagem_id=publicada.id
            )
        if ticket := servidor.get_channel(parceria.channel_id):
            aviso = criar_aviso(f"<@{parceria.user_id}>, sua comunidade já está em <#{canal.id}>!", titulo="📣 Parceria publicada")
            botao = discord.ui.Button(label="Ver publicação", url=_link(servidor.id, divulgacao))
            aviso.children[0].add_item(discord.ui.ActionRow(botao))
            try:
                await ticket.send(view=aviso, allowed_mentions=_so(parceria.user_id))
            except discord.HTTPException:
                log.exception("Publiquei a parceria %s, mas não consegui avisar no ticket", parceria.id)
        await self.encerrar(parceria, "Parceria publicada. Atendimento concluído! 💜")
        return True

    async def _pedir_liberacao(
        self, servidor: discord.Guild, parceria: Parceria, divulgacao: Divulgacao, alertas: list[str],
        banner: discord.Attachment | None,
    ) -> None:
        canal = await _canal_interno(servidor, CANAL_PARCERIAS_TEXTOS_ID)
        if canal is None:
            return
        try:
            arquivos = [await banner.to_file(filename=nome_do_banner(banner))] if banner else []
            imagem = f"attachment://{nome_do_banner(banner)}" if banner else None
            previa = await canal.send(
                view=cartao_conferir(parceria, divulgacao, alertas, imagem), files=arquivos, allowed_mentions=_so(*CHEFES)
            )
            await self.divulgacoes.localizar(divulgacao.id, canal.id, previa.id)
        except discord.HTTPException:
            log.exception("Não consegui mostrar a divulgação da parceria %s à equipe", parceria.id)
            await self._avisar_equipe(
                servidor, f"📝 Chegou o texto da parceria #{parceria.id}, mas não consegui mostrar a prévia: <#{parceria.channel_id}>"
            )
        await self._atualizar_cartao(servidor, parceria.id)

    async def _liberar_divulgacao(self, interaction: discord.Interaction, acao: str, id_: int) -> None:
        divulgacao = await self.divulgacoes.buscar(id_)
        parceria = await self.propostas.buscar(divulgacao.parceria_id) if divulgacao else None
        if parceria is None or parceria.guild_id != interaction.guild.id:
            await _dizer(interaction, "Não encontrei essa divulgação.")
        elif not e_equipe(interaction.user):
            await _dizer(interaction, "Esse botão é da equipe do Connect Club.")
        elif parceria.user_id == interaction.user.id and interaction.user.id not in CHEFES:
            await _dizer(interaction, "Você não pode liberar a própria divulgação.")
        elif divulgacao.situacao != CONFERIR:
            await _dizer(interaction, "Essa versão já foi resolvida ou trocada por uma mais nova.")
        elif not parceria.aberta:
            await _dizer(interaction, "Esse atendimento já foi encerrado.")
        elif acao == "devolver":
            await interaction.response.send_modal(FormularioAjuste(self, id_))
        else:
            await interaction.response.defer(ephemeral=True, thinking=True)
            banner = await self._achar_banner(interaction.guild, parceria, divulgacao)
            # Publicar troca o endereço guardado: a prévia deixa de ser a mensagem atual.
            previa = (divulgacao.canal_id, divulgacao.mensagem_id)
            if divulgacao.banner_anexo and banner is None:
                await _dizer(interaction, "O banner não está mais no ticket. Use **Pedir ajuste** para a pessoa mandar de novo.")
            elif not await self.divulgacoes.mudar(id_, CONFERIR, situacao=PUBLICANDO):
                await _dizer(interaction, "Essa versão já foi resolvida ou trocada por uma mais nova.")
            elif await self._publicar(interaction.guild, parceria, divulgacao, banner):
                publicada = _link(parceria.guild_id, divulgacao)
                await self._trocar_previa(interaction.guild, *previa, f"📣 Publicada por {interaction.user.mention}: {publicada}")
                await _dizer(interaction, "Publicado.")
            else:
                await _dizer(interaction, f"O Discord não me deixou publicar. Confira minhas permissões em <#{CANAL_PARCEIROS_ID}>.")

    async def devolver_divulgacao(self, interaction: discord.Interaction, id_: int, recado: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not e_equipe(interaction.user) or not await self.divulgacoes.mudar(id_, CONFERIR, situacao=DEVOLVIDA):
            await _dizer(interaction, "Essa versão já foi resolvida ou trocada por uma mais nova.")
            return
        divulgacao = await self.divulgacoes.buscar(id_)
        parceria = await self.propostas.buscar(divulgacao.parceria_id)
        await self._atualizar_cartao(interaction.guild, parceria.id)
        pedido = f"✏️ Ajuste pedido por {interaction.user.mention} na parceria #{parceria.id}:\n> {recado}"
        await self._trocar_previa(interaction.guild, divulgacao.canal_id, divulgacao.mensagem_id, pedido)
        ticket = interaction.guild.get_channel(parceria.channel_id)
        texto = f"<@{parceria.user_id}>, a equipe pediu um ajuste antes de publicar:\n> {recado}\n\nÉ só mandar a nova versão por aqui."
        try:
            await ticket.send(view=criar_aviso(texto, titulo="✏️ Ajuste na divulgação"), allowed_mentions=_so(parceria.user_id))
        except (discord.HTTPException, AttributeError):
            await _dizer(interaction, "Não consegui avisar no ticket.")
            return
        await _dizer(interaction, "Pedido enviado no ticket.")

    async def _trocar_previa(
        self, servidor: discord.Guild, canal_id: int | None, mensagem_id: int | None, texto: str
    ) -> None:
        """Troca a prévia pelo resultado, para ninguém clicar de novo."""
        canal = servidor.get_channel(canal_id) if canal_id else None
        if canal is None:
            return
        try:
            previa = canal.get_partial_message(mensagem_id)
            await previa.edit(view=criar_aviso(texto), attachments=[], allowed_mentions=SEM_MENCOES)
        except discord.HTTPException:
            log.warning("Não consegui atualizar a prévia da divulgação.")

    async def _achar_banner(
        self, servidor: discord.Guild, parceria: Parceria, divulgacao: Divulgacao
    ) -> discord.Attachment | None:
        ticket = servidor.get_channel(parceria.channel_id)
        if ticket is None or divulgacao.banner_mensagem is None:
            return None
        try:
            mensagem = await ticket.fetch_message(divulgacao.banner_mensagem)
        except discord.HTTPException:
            return None
        return discord.utils.get(mensagem.attachments, id=divulgacao.banner_anexo)

    # Equipe ----------------------------------------------------------------------
    async def _avisar_equipe(self, servidor: discord.Guild, texto: str) -> None:
        canal = await _canal_interno(servidor, CANAL_PARCERIAS_SOLICITACOES_ID)
        if canal is None:
            return
        texto += "\n" + " ".join(f"<@{id_}>" for id_ in CHEFES)
        try:
            await canal.send(
                view=discord.ui.LayoutView(timeout=None).add_item(discord.ui.TextDisplay(texto)),
                allowed_mentions=_so(*CHEFES),
            )
        except discord.HTTPException:
            log.exception("Não consegui avisar a equipe sobre a parceria")

    async def _chamar_equipe(self, parceria: Parceria, motivo: str) -> str:
        if parceria.avisos == EQUIPE_CHAMADA:
            return "A equipe já foi chamada e vai responder por aqui."
        await self.propostas.atualizar(parceria.id, avisos=EQUIPE_CHAMADA)
        motivo = discord.utils.escape_markdown(motivo)
        await self._avisar_equipe(
            self.bot.get_guild(parceria.guild_id), f"🙋 Precisam de vocês na parceria #{parceria.id}, <#{parceria.channel_id}>: {motivo}"
        )
        return "Equipe avisada. Alguém responde por aqui assim que puder."

    async def _assumir(self, parceria: Parceria, quem: discord.Member) -> None:
        etapa = EQUIPE if parceria.etapa == TRIAGEM else parceria.etapa
        await self.propostas.atualizar(parceria.id, assumida_por=quem.id, etapa=etapa, ativo_em=int(time.time()))
        await self._atualizar_cartao(quem.guild, parceria.id)

    async def _atualizar_cartao(self, servidor: discord.Guild, id_: int) -> None:
        """Um cartão por solicitação, sempre com a situação atual."""
        async with self._cartoes.setdefault(id_, asyncio.Lock()):
            parceria = await self.propostas.buscar(id_)
            canal = await _canal_interno(servidor, CANAL_PARCERIAS_SOLICITACOES_ID)
            if canal is None:
                return
            view = cartao_equipe(
                parceria, await self.propostas.anteriores(parceria), await self._situacao_divulgacao(parceria)
            )
            try:
                if parceria.cartao_id is not None:
                    try:
                        await canal.get_partial_message(parceria.cartao_id).edit(view=view, allowed_mentions=SEM_MENCOES)
                        return
                    except discord.NotFound:
                        pass
                enviado = await canal.send(view=view, allowed_mentions=SEM_MENCOES)
                await self.propostas.atualizar(id_, cartao_id=enviado.id)
            except discord.HTTPException:
                log.exception("Não consegui atualizar o cartão da parceria %s", id_)

    async def decidir(self, interaction: discord.Interaction, id_: int, aprovar: bool, recado: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        etapa = APROVADA if aprovar else RECUSADA
        if not e_equipe(interaction.user) or not await self.propostas.avancar(
            id_, (TRIAGEM, EQUIPE), etapa=etapa, decidida_por=interaction.user.id
        ):
            await _dizer(interaction, "Essa proposta já foi decidida ou encerrada.")
            return
        parceria = await self.propostas.buscar(id_)
        titulo = "🎉 Parceria aprovada!" if aprovar else "Sobre a sua proposta"
        texto = (
            f"<@{parceria.user_id}>, o Connect Club topou a parceria. Seja bem-vindo(a)!"
            if aprovar
            else f"<@{parceria.user_id}>, obrigada pelo interesse. Desta vez, a equipe decidiu não seguir com a parceria."
        )
        if recado:
            texto += f"\n\n**{'Próximos passos' if aprovar else 'Motivo'}:** {recado}"
        canal = interaction.guild.get_channel(parceria.channel_id)
        entregue = canal is not None
        if canal is not None:
            try:
                await canal.send(
                    view=criar_aviso(texto, titulo=titulo),
                    allowed_mentions=_so(parceria.user_id),
                )
            except discord.HTTPException:
                entregue = False
                log.exception("Não consegui publicar a decisão da parceria %s", id_)
        if aprovar:
            # A Roxy volta a conduzir: falta pedir o texto e publicar.
            respostas = max(1, min(parceria.respostas, MAX_RESPOSTAS - RESPOSTAS_DIVULGACAO))
            await self.propostas.atualizar(id_, assumida_por=None, respostas=respostas)
            await self._atualizar_cartao(interaction.guild, id_)
            if entregue:
                self._em_segundo_plano(self._enfileirar(canal, id_))
        else:
            await self.encerrar(parceria, "A proposta foi respondida pela equipe.")
        feito = (
            f"aprovada. Vou pedir o texto no ticket e levar para vocês publicarem em <#{CANAL_PARCERIAS_TEXTOS_ID}>"
            if aprovar
            else "recusada e ticket encerrado"
        )
        await _dizer(interaction, f"Parceria #{id_} {feito}." + ("" if entregue else " Não consegui avisar no ticket."))

    # Encerramento ----------------------------------------------------------------
    async def encerrar(self, parceria: Parceria, motivo: str) -> bool:
        """Fecha o ticket, guarda a conversa com as solicitações e deixa o canal só para leitura."""
        if not await self.propostas.fechar(parceria.id):
            return False
        self.tickets.discard(parceria.channel_id)
        # Encerrar não apaga uma decisão já tomada.
        if (await self.propostas.buscar(parceria.id)).etapa in (TRIAGEM, EQUIPE):
            await self.propostas.atualizar(parceria.id, etapa=ENCERRADA)
        servidor = self.bot.get_guild(parceria.guild_id)
        await self._atualizar_cartao(servidor, parceria.id)
        self._cartoes.pop(parceria.id, None)
        canal = servidor.get_channel(parceria.channel_id)
        if canal is None:
            return True
        try:
            await self._guardar_conversa(servidor, canal, parceria.id)
        except discord.HTTPException:
            log.exception("Não consegui guardar a conversa do ticket %s", canal.id)
            motivo += "\n⚠️ Não consegui guardar a conversa. Não apaguem este canal antes de copiá-la."
        try:
            await canal.send(view=cartao_encerrado(parceria, motivo), allowed_mentions=SEM_MENCOES)
            if membro := servidor.get_member(parceria.user_id):
                await canal.set_permissions(membro, view_channel=True, read_message_history=True, send_messages=False)
        except discord.HTTPException:
            log.exception("O ticket %s foi encerrado, mas não consegui deixá-lo só para leitura", canal.id)
        return True

    async def _guardar_conversa(self, servidor: discord.Guild, canal: discord.TextChannel, id_: int) -> None:
        destino = await _canal_interno(servidor, CANAL_PARCERIAS_SOLICITACOES_ID)
        if destino is None:
            return
        linhas = []
        async for mensagem in canal.history(limit=1000, oldest_first=True):
            anexos = "".join(f" [anexo: {anexo.filename}]" for anexo in mensagem.attachments)
            quando = mensagem.created_at.astimezone(FUSO)
            linhas.append(f"[{quando:%d/%m/%Y %H:%M}] {mensagem.author.name}: {texto_da_mensagem(mensagem)}{anexos}")
        nome = f"parceria-{id_}.txt"
        cartao = discord.ui.Container(
            discord.ui.TextDisplay(f"📄 Conversa da parceria #{id_}"),
            discord.ui.File(f"attachment://{nome}"),
            accent_color=COR_ROXY,
        )
        await destino.send(
            view=discord.ui.LayoutView(timeout=None).add_item(cartao),
            file=discord.File(io.BytesIO("\n".join(linhas).encode()), filename=nome),
            allowed_mentions=SEM_MENCOES,
        )

    async def _apagar(self, interaction: discord.Interaction, parceria: Parceria) -> None:
        canal = interaction.guild.get_channel(parceria.channel_id)
        if parceria.aberta or canal is None:
            await _dizer(interaction, "Encerre o atendimento antes de apagar o canal.")
            return
        await _dizer(interaction, "Apagando o canal.")
        try:
            await canal.delete(reason=f"Ticket de parceria apagado por {interaction.user.id}")
        except discord.HTTPException:
            log.exception("Não consegui apagar o ticket %s", canal.id)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, canal: discord.abc.GuildChannel) -> None:
        if canal.id in self.tickets and (parceria := await self.propostas.do_canal(canal.id)):
            await self.encerrar(parceria, "")

    @commands.Cog.listener()
    async def on_member_remove(self, membro: discord.Member) -> None:
        if self.tickets and (parceria := await self.propostas.da_pessoa(membro.guild.id, membro.id)):
            await self.encerrar(parceria, "Quem pediu a parceria saiu do servidor.")

    # Acompanhamento --------------------------------------------------------------
    @tasks.loop(minutes=10)
    async def rotina(self) -> None:
        for parceria in await self.propostas.abertas():
            try:
                await self._acompanhar(parceria)
            except Exception:
                log.exception("Falha ao acompanhar a parceria %s", parceria.id)

    @rotina.before_loop
    async def _aguardar(self) -> None:
        await self.bot.wait_until_ready()
        for parceria in await self.propostas.abertas():
            self._em_segundo_plano(self._retomar(parceria))

    async def _acompanhar(self, parceria: Parceria) -> None:
        """Ninguém fica esquecido: lembra o visitante, encerra o que parou e cobra a equipe."""
        servidor = self.bot.get_guild(parceria.guild_id)
        canal = servidor.get_channel(parceria.channel_id) if servidor else None
        if servidor is None:
            return
        if canal is None:
            await self.encerrar(parceria, "")
            return
        parada = time.time() - parceria.ativo_em
        espera_visitante = parceria.etapa == TRIAGEM and parceria.avisos in (0, VISITANTE_LEMBRADO)
        divulgacao = await self.divulgacoes.atual(parceria.id) if parceria.etapa == APROVADA else None
        if divulgacao is not None and divulgacao.situacao == PUBLICADA:
            # A Roxy caiu entre publicar e fechar o ticket.
            await self.encerrar(parceria, "Parceria publicada. Atendimento concluído! 💜")
            return
        liberar = divulgacao is not None and divulgacao.situacao == CONFERIR
        espera_equipe = parceria.avisos == EQUIPE_CHAMADA or (
            (parceria.etapa == EQUIPE or liberar) and parceria.avisos != EQUIPE_EM_DIA
        )
        falta_texto = parceria.etapa == APROVADA and divulgacao is None and parceria.avisos in (0, EQUIPE_EM_DIA)
        if espera_visitante and parada > ENCERRAR_PARADO:
            await self.encerrar(parceria, "Ficou três dias sem resposta, então encerrei por aqui.")
        elif parada > LEMBRAR_VISITANTE and (falta_texto or (espera_visitante and parceria.avisos == 0)):
            await self.propostas.atualizar(parceria.id, avisos=VISITANTE_LEMBRADO)
            aviso = f"<@{parceria.user_id}>, " + (
                "só falta o texto de divulgação para a parceria ir ao ar. Se tiver um banner, manda junto. 💜"
                if falta_texto
                else "sua proposta ainda está aberta. Quando puder, responde aqui para eu levar à equipe. 💜"
            )
            await canal.send(
                view=discord.ui.LayoutView(timeout=None).add_item(discord.ui.TextDisplay(aviso)),
                allowed_mentions=_so(parceria.user_id),
            )
        elif espera_equipe and parada > COBRAR_EQUIPE:
            await self.propostas.atualizar(parceria.id, avisos=EQUIPE_EM_DIA)
            await self._avisar_equipe(servidor, f"⏳ A parceria #{parceria.id} espera vocês há mais de um dia: {canal.mention}")

    async def texto_situacao(self, servidor: int, numero: int | None = None) -> str:
        """Para a Roxy contar à gerência, na conversa."""
        if numero is None:
            abertas = await self.propostas.abertas(servidor)
            return "\n".join(
                f"#{p.id} {dados_de(p)['comunidade']}: {ETAPAS[p.etapa]}, <#{p.channel_id}>" for p in abertas
            )[:4000] or "Nenhuma proposta aberta."
        parceria = await self.propostas.buscar(numero)
        if parceria is None or parceria.guild_id != servidor:
            return "Não existe proposta com esse número."
        linhas = [f"Parceria #{parceria.id}, {ETAPAS[parceria.etapa]}, ticket <#{parceria.channel_id}>"]
        if divulgacao := await self._situacao_divulgacao(parceria):
            linhas.append(f"Divulgação: {divulgacao}")
        linhas += [f"{CAMPOS[campo]}: {valor}" for campo, valor in dados_de(parceria).items()]
        return "\n".join([*linhas, parceria.verificacao, parceria.dossie])[:5000]


def _link(servidor: int, divulgacao: Divulgacao) -> str:
    return f"https://discord.com/channels/{servidor}/{divulgacao.canal_id}/{divulgacao.mensagem_id}"


def _so(*pessoas: int) -> discord.AllowedMentions:
    """Notifica só estas pessoas."""
    return discord.AllowedMentions(users=[discord.Object(pessoa) for pessoa in pessoas], roles=False, everyone=False)


async def _canal_interno(servidor: discord.Guild, canal_id: int) -> discord.TextChannel | discord.Thread | None:
    """O canal definido ou, se a Roxy não puder escrever nele, o da gerência: nenhuma proposta pode se perder."""
    canal = await buscar_canal(servidor, canal_id)
    if canal is not None:
        la = canal.permissions_for(servidor.me)
        if la.view_channel and la.send_messages:
            return canal
    log.error("Sem acesso ao canal de parcerias %s; usando o da gerência.", canal_id)
    return await buscar_canal(servidor, CANAL_GERENCIA_ID)


def _nome_de_canal(nome: str) -> str:
    return simplificar(nome).replace(" ", "-")[:60] or "proposta"


def _permissoes(
    servidor: discord.Guild, membro: discord.Member
) -> dict[discord.Role | discord.Member, discord.PermissionOverwrite]:
    # O Discord recusa a criação se eu tentar dar uma permissão que não tenho.
    minhas = servidor.me.guild_permissions
    conversar = ("view_channel", "send_messages", "read_message_history", "attach_files", "embed_links")
    falar = {nome: True for nome in conversar if getattr(minhas, nome)}
    gestao = {nome: True for nome in ("manage_channels", "manage_messages", "external_emojis") if getattr(minhas, nome)}
    permissoes: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {
        servidor.default_role: discord.PermissionOverwrite(view_channel=False),
        membro: discord.PermissionOverwrite(**falar),
        servidor.me: discord.PermissionOverwrite(**falar, **gestao),
    }
    for cargo in servidor.roles:
        # Administradores já veem tudo, e cargos de bots não atendem ninguém.
        if not cargo.is_default() and not cargo.managed and not cargo.permissions.administrator and _gerencia(cargo.permissions):
            permissoes[cargo] = discord.PermissionOverwrite(**falar)
    return permissoes


async def _dizer(interaction: discord.Interaction, texto: str) -> None:
    """Resposta que só quem clicou vê."""
    enviar = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await enviar(view=criar_aviso(texto), ephemeral=True, allowed_mentions=SEM_MENCOES)


def _registrar_falha(tarefa: asyncio.Task) -> None:
    if not tarefa.cancelled() and (erro := tarefa.exception()):
        log.error("Falha no atendimento de parceria", exc_info=erro)
