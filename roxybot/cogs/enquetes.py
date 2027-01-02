"""Enquetes nativas do Discord: por comando, por formulário ou pedindo para a Roxy.

É a única mensagem dela sem Componentes V2: o Discord não aceita os dois juntos.
O resultado final sai sozinho no canal quando o tempo acaba.
"""

import logging
import re
import unicodedata
from datetime import timedelta

import discord
from discord.ext import commands

from ..equipe import CHEFES
from ..utils.componentes import COR_ROXY, dizer, responder
from ..utils.membros import simplificar
from ..utils.texto import emojis_de_verdade

log = logging.getLogger(__name__)

# Limites do Discord.
MAX_PERGUNTA, MAX_OPCAO, MAX_OPCOES, MAX_HORAS = 300, 55, 10, 768
DURACOES = {1: "1 hora", 4: "4 horas", 8: "8 horas", 24: "1 dia", 72: "3 dias", 168: "1 semana", 336: "2 semanas", 768: "32 dias"}
PADRAO = 24
CANAIS = [discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.public_thread]
EMOJI_DO_SERVIDOR = re.compile(r"^<a?:\w+:\d+>$")
SEM_MENCOES = discord.AllowedMentions.none()

AJUDA = """\
## 📊 Criar enquete
Toque no botão para montar a enquete e escolher o canal.
-# Atalho: `{p}enquete Pergunta | opção 1 | opção 2` publica aqui mesmo, por 1 dia.
-# Para encerrar antes do tempo: `{p}encerrar-enquete`, respondendo à enquete."""


def pode_criar(pessoa: discord.Member, canal) -> bool:
    """Quem cuida das mensagens daquele canal. Assim, ninguém usa a Roxy para publicar onde não poderia."""
    permissoes = canal.permissions_for(pessoa)
    return pessoa.id in CHEFES or (permissoes.view_channel and permissoes.manage_messages)


def _e_emoji(texto: str) -> bool:
    if EMOJI_DO_SERVIDOR.match(texto):
        return True
    # Os enfeites de texto, como ✦, não servem de emoji em uma enquete.
    return len(texto) <= 12 and (ord(texto[0]) >= 0x1F000 or "\ufe0f" in texto or "\u20e3" in texto)


def separar_emoji(opcao: str) -> tuple[str | None, str]:
    """ "🍕 Pizza" vira ("🍕", "Pizza"), para o emoji sair no lugar certo."""
    primeiro, _, resto = opcao.partition(" ")
    return (primeiro, resto.strip()) if resto.strip() and _e_emoji(primeiro) else (None, opcao)


def montar(servidor: discord.Guild, pergunta: str, opcoes: list[str], horas: int, varias: bool, *, emojis: bool = True) -> discord.Poll:
    """Confere tudo antes de publicar. Levanta ValueError com uma frase que a pessoa consegue resolver."""
    pergunta = " ".join(pergunta.split())
    opcoes = [" ".join(emojis_de_verdade(servidor, opcao).split()) for opcao in opcoes if opcao.strip()]
    if not pergunta:
        raise ValueError("Faltou a pergunta.")
    if len(pergunta) > MAX_PERGUNTA:
        raise ValueError(f"A pergunta passou de {MAX_PERGUNTA} caracteres.")
    if not 2 <= len(opcoes) <= MAX_OPCOES:
        raise ValueError(f"Uma enquete tem de 2 a {MAX_OPCOES} opções. Recebi {len(opcoes)}.")
    if not 1 <= horas <= MAX_HORAS:
        raise ValueError("A enquete pode durar de 1 hora a 32 dias.")
    enquete = discord.Poll(question=pergunta, duration=timedelta(hours=horas), multiple=varias)
    textos = []
    for opcao in opcoes:
        emoji, texto = separar_emoji(opcao)
        if not emojis:
            emoji, texto = None, texto if emoji and EMOJI_DO_SERVIDOR.match(emoji) else opcao
        if len(texto) > MAX_OPCAO:
            raise ValueError(f"“{texto[:30]}…” passou de {MAX_OPCAO} caracteres. Encurte essa opção.")
        textos.append(unicodedata.normalize("NFC", texto).casefold())
        enquete.add_answer(text=texto, emoji=emoji)
    if len(set(textos)) < len(textos):
        raise ValueError("Tem opção repetida.")
    return enquete


def achar_canal(servidor: discord.Guild, busca: str):
    numero = re.sub(r"\D", "", busca)
    if len(numero) > 15:
        return servidor.get_channel_or_thread(int(numero))
    alvo = simplificar(busca)
    achados = [canal for canal in servidor.text_channels if alvo and simplificar(canal.name) == alvo]
    return achados[0] if len(achados) == 1 else None


class Formulario(discord.ui.Modal, title="Criar enquete"):
    def __init__(self, cog: "Enquetes", canal, digitado: dict | None = None) -> None:
        super().__init__(timeout=1800)
        self.cog, digitado = cog, digitado or {}
        self.pergunta = discord.ui.TextInput(
            max_length=MAX_PERGUNTA, placeholder="Ex.: Qual vai ser o próximo evento?", default=digitado.get("pergunta")
        )
        self.opcoes = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, max_length=900, placeholder="🎮 Noite de jogos\n🎤 Karaokê\n🎬 Sessão de filme",
            default="\n".join(digitado.get("opcoes", ())) or None,
        )
        horas = digitado.get("horas", PADRAO)
        self.duracao = discord.ui.Select(
            options=[discord.SelectOption(label=nome, value=str(h), default=h == horas) for h, nome in DURACOES.items()]
        )
        self.canal = discord.ui.ChannelSelect(channel_types=CANAIS, default_values=[canal], required=True)
        self.varias = discord.ui.Checkbox(default=digitado.get("varias", False))
        for texto, dica, parte in (
            ("Pergunta", None, self.pergunta),
            ("Opções", "Uma por linha, de 2 a 10. Pode começar com um emoji.", self.opcoes),
            ("Duração", None, self.duracao),
            ("Canal", None, self.canal),
            ("Permitir mais de uma resposta", None, self.varias),
        ):
            self.add_item(discord.ui.Label(text=texto, description=dica, component=parte))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.receber(
            interaction, self.canal.values[0].id,
            {
                "pergunta": self.pergunta.value, "opcoes": self.opcoes.value.splitlines(),
                "horas": int(self.duracao.values[0]), "varias": self.varias.value,
            },
        )


class Enquetes(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def publicar(
        self, pessoa: discord.Member, canal, pergunta: str, opcoes: list[str], horas: int = PADRAO, varias: bool = False
    ) -> discord.Message:
        """O caminho de todas as enquetes. ValueError explica o que falta."""
        if canal is None:
            raise ValueError("Não encontrei esse canal.")
        if not pode_criar(pessoa, canal):
            raise ValueError(f"Para criar enquete em <#{canal.id}>, a pessoa precisa de **Gerenciar mensagens** nele.")
        minhas = canal.permissions_for(canal.guild.me)
        falar = minhas.send_messages_in_threads if isinstance(canal, discord.Thread) else minhas.send_messages
        if not (minhas.view_channel and falar and minhas.send_polls):
            raise ValueError(f"Em <#{canal.id}>, eu preciso de **Ver canal**, **Enviar mensagens** e **Criar enquetes**.")
        dados = (canal.guild, pergunta, opcoes, horas, varias)
        try:
            mensagem = await canal.send(poll=montar(*dados), allowed_mentions=SEM_MENCOES)
        except discord.HTTPException as erro:
            if erro.status != 400:
                raise
            # O Discord recusou algum emoji: a enquete sai com ele no texto.
            mensagem = await canal.send(poll=montar(*dados, emojis=False), allowed_mentions=SEM_MENCOES)
        log.info("Enquete %s criada por %s", mensagem.id, pessoa.id)
        return mensagem

    @commands.command(name="enquete", aliases=["criar-enquete", "poll"])
    @commands.guild_only()
    async def enquete(self, ctx: commands.Context, *, texto: str = "") -> None:
        if not pode_criar(ctx.author, ctx.channel):
            raise commands.MissingPermissions(["manage_messages"])
        if texto.strip():
            pergunta, *opcoes = re.split(r"\s*[|\n]\s*", texto.strip())
            try:
                await self.publicar(ctx.author, ctx.channel, pergunta, opcoes)
            except ValueError as erro:
                await responder(ctx, f"{erro}\nUse assim: `{ctx.clean_prefix}enquete Pergunta | opção 1 | opção 2`.")
            return
        caixa = discord.ui.Container(accent_color=COR_ROXY)
        caixa.add_item(discord.ui.TextDisplay(AJUDA.format(p=ctx.clean_prefix)))
        caixa.add_item(discord.ui.ActionRow(self._botao("Criar enquete", "📊")))
        await ctx.send(view=discord.ui.LayoutView(timeout=600).add_item(caixa), allowed_mentions=SEM_MENCOES, delete_after=600)

    def _botao(self, rotulo: str, emoji: str, digitado: dict | None = None) -> discord.ui.Button:
        botao = discord.ui.Button(label=rotulo, emoji=emoji, style=discord.ButtonStyle.primary)

        async def abrir(interaction: discord.Interaction) -> None:
            if not pode_criar(interaction.user, interaction.channel):
                await dizer(interaction, "Só quem pode **Gerenciar mensagens** cria enquetes.")
                return
            await interaction.response.send_modal(Formulario(self, interaction.channel, digitado))

        botao.callback = abrir
        return botao

    async def receber(self, interaction: discord.Interaction, canal_id: int, digitado: dict) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        canal = interaction.guild.get_channel_or_thread(canal_id)
        try:
            mensagem = await self.publicar(interaction.user, canal, **digitado)
        except (ValueError, discord.HTTPException) as erro:
            if not isinstance(erro, ValueError):
                log.exception("Não consegui publicar a enquete")
            motivo = str(erro) if isinstance(erro, ValueError) else "O Discord recusou a enquete. Confira os textos e tente de novo."
            caixa = discord.ui.Container(discord.ui.TextDisplay(f"❌ {motivo}"), accent_color=COR_ROXY)
            caixa.add_item(discord.ui.ActionRow(self._botao("Corrigir", "✏️", digitado)))
            view = discord.ui.LayoutView(timeout=600).add_item(caixa)
            await interaction.followup.send(view=view, ephemeral=True, allowed_mentions=SEM_MENCOES)
            return
        await dizer(interaction, f"📊 Enquete publicada: {mensagem.jump_url}")

    @commands.command(name="encerrar-enquete", aliases=["fechar-enquete"])
    @commands.guild_only()
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def encerrar(self, ctx: commands.Context) -> None:
        """A enquete respondida ou, sem resposta, a última que a Roxy abriu no canal."""
        if not pode_criar(ctx.author, ctx.channel):
            raise commands.MissingPermissions(["manage_messages"])
        mensagem = await self._achar(ctx)
        if mensagem is None:
            await responder(ctx, "Não achei uma enquete minha aberta neste canal. Responda à enquete com este comando.")
        elif mensagem.author.id != ctx.guild.me.id:
            await responder(ctx, "Só quem criou a enquete consegue encerrar, e essa não é minha.")
        else:
            await mensagem.end_poll()
            await responder(ctx, "📊 Enquete encerrada. O resultado aparece aqui em instantes.")

    @staticmethod
    async def _achar(ctx: commands.Context) -> discord.Message | None:
        if ctx.message.reference and ctx.message.reference.message_id:
            try:
                mensagem = await ctx.channel.fetch_message(ctx.message.reference.message_id)
            except discord.NotFound:
                return None
            return mensagem if mensagem.poll and not mensagem.poll.is_finalised() else None
        async for mensagem in ctx.channel.history(limit=100):
            if mensagem.author.id == ctx.guild.me.id and mensagem.poll and not mensagem.poll.is_finalised():
                return mensagem
        return None
