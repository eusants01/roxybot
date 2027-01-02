"""!editar: muda qualquer mensagem da Roxy pelo Discord, com prévia, sem deploy."""

import logging
from functools import partial

import discord
from discord.ext import commands

from ..database import Database
from ..equipe import CHEFES
from ..textos import Editavel, Mensagem, completar, conferir, de_editar, para_editar
from ..utils.componentes import COR_ROXY, criar_aviso, dizer

log = logging.getLogger(__name__)
SEM_MENCOES = discord.AllowedMentions.none()
VALIDADE = 600

SIMBOLOS = "✦ ✧ ⋆ ˚ ₊ ⊹ ♡ ୨୧ ꒰ ꒱ ໒꒱ ┊ │ ╭ ╰ ├ ➤ ↳ » • ・ ① ② ③ ④ ⑤ ☰ ✓ ✕ ⚠"
AJUDA = (
    "## ✏️ Editar mensagens\n"
    "Escolha uma mensagem para ver a prévia e mudar o texto. Vale na hora, sem deploy."
)
DICAS = (
    "**Dicas**\n"
    "» Emoji do servidor: escreva `:nome:`. Canal: escreva `#nome-do-canal`.\n"
    "» Campo vazio volta ao texto original. Só um `-` esconde aquela parte.\n"
    "» `## ` título, `**negrito**`, `-# ` letra pequena, `> ` citação.\n"
    f"» Símbolos para copiar:\n```\n{SIMBOLOS}\n```"
)


def pode_editar(pessoa: discord.Member) -> bool:
    return pessoa.id in CHEFES or pessoa.guild_permissions.manage_guild


def _so_gestao(ctx: commands.Context) -> bool:
    if ctx.guild is None:
        raise commands.NoPrivateMessage
    if not pode_editar(ctx.author):
        raise commands.MissingPermissions(["manage_guild"])
    return True


class Formulario(discord.ui.Modal):
    def __init__(self, cog: "Editor", mensagem: Mensagem, valores: dict[str, str]) -> None:
        super().__init__(title=f"Editar • {mensagem.nome}"[:45], timeout=1800)
        self.cog, self.mensagem, self.partes = cog, mensagem, {}
        for chave, campo in mensagem.campos.items():
            self.partes[chave] = discord.ui.TextInput(
                style=discord.TextStyle.short if campo.curto else discord.TextStyle.paragraph,
                default=valores.get(chave) or None, required=False, max_length=campo.maximo, placeholder="Vazio = texto original",
            )
            self.add_item(
                discord.ui.Label(text=campo.nome[:45], description=campo.dica[:100] or None, component=self.partes[chave])
            )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.salvar(interaction, self.mensagem.chave, {chave: parte.value for chave, parte in self.partes.items()})


class Editor(commands.Cog):
    """Cada módulo diz, em `editaveis()`, o que dá para mudar, como mostrar e como pôr no ar."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.textos = database.textos

    def editaveis(self) -> dict[str, Editavel]:
        todos = (item for cog in self.bot.cogs.values() if cog is not self and hasattr(cog, "editaveis") for item in cog.editaveis())
        return {item.mensagem.chave: item for item in todos}

    @commands.command(name="editar", aliases=["editar-mensagens"])
    @commands.check(_so_gestao)
    async def editar(self, ctx: commands.Context) -> None:
        """Lista as mensagens. A prévia e o formulário só aparecem para quem clicou."""
        await ctx.send(view=self._menu(ctx.guild), allowed_mentions=SEM_MENCOES, delete_after=VALIDADE)

    def _menu(self, servidor: discord.Guild) -> discord.ui.LayoutView:
        opcoes = [
            discord.SelectOption(
                label=m.nome, value=m.chave, emoji=m.icone,
                description=m.descricao + (" • editada" if self.textos.foi_editada(servidor.id, m) else ""),
            )
            for m in (item.mensagem for item in self.editaveis().values())
        ]
        menu = discord.ui.Select(placeholder="Qual mensagem você quer mudar?", options=opcoes[:25])

        async def escolheu(interaction: discord.Interaction) -> None:
            await self.abrir(interaction, menu.values[0])

        menu.callback = escolheu
        caixa = discord.ui.Container(accent_color=COR_ROXY)
        caixa.add_item(discord.ui.TextDisplay(AJUDA))
        caixa.add_item(discord.ui.ActionRow(menu))
        caixa.add_item(discord.ui.Separator())
        caixa.add_item(discord.ui.TextDisplay(DICAS))
        return discord.ui.LayoutView(timeout=VALIDADE).add_item(caixa)

    async def _permitido(self, interaction: discord.Interaction, chave: str) -> Editavel | None:
        """Conferido a cada clique: o menu fica no canal, e qualquer um pode tocar nele."""
        if not isinstance(interaction.user, discord.Member) or not pode_editar(interaction.user):
            await dizer(interaction, "Só quem pode **Gerenciar Servidor** edita as mensagens.")
            return None
        if (item := self.editaveis().get(chave)) is None:
            await dizer(interaction, "Essa mensagem não existe mais. Use `!editar` de novo.")
        return item

    # Passo 1: prévia ---------------------------------------------------------------
    async def abrir(self, interaction: discord.Interaction, chave: str) -> None:
        if (item := await self._permitido(interaction, chave)) is None:
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self._mostrar(interaction, item, self.textos.de(interaction.guild.id, item.mensagem), "Está assim agora.")

    async def _mostrar(self, interaction: discord.Interaction, item: Editavel, textos: dict[str, str], aviso: str) -> None:
        mensagem = item.mensagem
        botoes = [self._botao("Editar", "✏️", discord.ButtonStyle.primary, partial(self.formulario, chave=mensagem.chave))]
        if self.textos.foi_editada(interaction.guild.id, mensagem):
            botoes.append(
                self._botao("Voltar ao original", "↩️", discord.ButtonStyle.secondary, partial(self.restaurar, chave=mensagem.chave))
            )
        controles = (discord.ui.TextDisplay(f"-# {mensagem.icone} **{mensagem.nome}** • {aviso}"), discord.ui.ActionRow(*botoes))
        try:
            view = _so_visual(item.previa(interaction.user, textos))
            view.timeout = VALIDADE
            for parte in controles:
                view.add_item(parte)
            await interaction.followup.send(view=view, ephemeral=True, allowed_mentions=SEM_MENCOES)
        except (discord.HTTPException, ValueError):
            # Por exemplo, um emoji que o Discord recusou: a pessoa ainda precisa conseguir corrigir.
            log.exception("Não consegui mostrar a prévia de %s", mensagem.chave)
            view = criar_aviso(f"{aviso} Não consegui montar a prévia.")
            view.add_item(discord.ui.ActionRow(*(self._botao(b.label, str(b.emoji), b.style, b.callback) for b in botoes)))
            await interaction.followup.send(view=view, ephemeral=True, allowed_mentions=SEM_MENCOES)

    @staticmethod
    def _botao(rotulo: str, emoji: str, estilo: discord.ButtonStyle, acao) -> discord.ui.Button:
        botao = discord.ui.Button(label=rotulo, emoji=emoji, style=estilo)
        botao.callback = acao
        return botao

    # Passo 2: formulário -----------------------------------------------------------
    async def formulario(self, interaction: discord.Interaction, chave: str, digitado: dict[str, str] | None = None) -> None:
        if (item := await self._permitido(interaction, chave)) is None:
            return
        valores = digitado
        if valores is None:
            atuais = self.textos.de(interaction.guild.id, item.mensagem)
            # A parte escondida volta como "-", para não reaparecer ao salvar outra coisa.
            valores = {
                c: para_editar(interaction.guild, texto) or ("-" if item.mensagem.campos[c].padrao else "")
                for c, texto in atuais.items()
            }
        await interaction.response.send_modal(Formulario(self, item.mensagem, valores))

    # Passo 3: conferir, salvar e publicar ------------------------------------------
    async def salvar(self, interaction: discord.Interaction, chave: str, digitado: dict[str, str]) -> None:
        if (item := await self._permitido(interaction, chave)) is None:
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        servidor, mensagem = interaction.guild, item.mensagem
        valores = {c: de_editar(servidor, digitado.get(c, "").strip("\n ")) for c in mensagem.campos}
        try:
            conferir(mensagem, valores)
        except ValueError as erro:
            # O que a pessoa escreveu não se perde: o botão reabre o formulário preenchido.
            view = criar_aviso(f"❌ {erro}\nNada mudou ainda.")
            corrigir = partial(self.formulario, chave=chave, digitado=digitado)
            view.add_item(discord.ui.ActionRow(self._botao("Corrigir", "✏️", discord.ButtonStyle.primary, corrigir)))
            view.timeout = VALIDADE
            await interaction.followup.send(view=view, ephemeral=True, allowed_mentions=SEM_MENCOES)
            return
        await self.textos.salvar(servidor.id, mensagem, valores)
        log.info("Mensagem %s editada por %s", chave, interaction.user.id)
        await self._mostrar(interaction, item, completar(mensagem, valores), f"Salvo! {await self._publicar(item, servidor)}")

    async def restaurar(self, interaction: discord.Interaction, chave: str) -> None:
        if (item := await self._permitido(interaction, chave)) is None:
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.textos.salvar(interaction.guild.id, item.mensagem, {})
        publicado = await self._publicar(item, interaction.guild)
        await self._mostrar(interaction, item, item.mensagem.originais, f"Texto original de volta. {publicado}")

    async def _publicar(self, item: Editavel, servidor: discord.Guild) -> str:
        try:
            return await item.publicar(servidor)
        except (discord.HTTPException, ValueError):
            log.exception("Texto salvo, mas não publicado: %s", item.mensagem.chave)
            return "Mas não consegui atualizar o painel: confira minhas permissões no canal."


def _so_visual(view: discord.ui.LayoutView) -> discord.ui.LayoutView:
    """Tira os botões da prévia, para ninguém abrir um pedido ou ticket sem querer."""
    for caixa in view.children:
        for linha in [parte for parte in getattr(caixa, "children", ()) if isinstance(parte, discord.ui.ActionRow)]:
            caixa.remove_item(linha)
        if isinstance(getattr(caixa, "children", [None])[-1], discord.ui.Separator):
            caixa.remove_item(caixa.children[-1])
    return view
