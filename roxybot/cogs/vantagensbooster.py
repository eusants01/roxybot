"""Painel V2 com as vantagens de Booster e Contribuidor Premium."""

import asyncio
from functools import partial

import discord
from discord.ext import commands

from ..database import Database
from ..textos import Campo, Editavel, Mensagem
from ..utils.componentes import criar_painel, responder
from ..utils.envio import buscar_canal
from ..utils.paineis_booster import publicar_painel

CANAL_BENEFICIOS_ID = 1588280258669445274

# ─── TEXTOS PARA EDITAR ──────────────────────────────────────────────────
# Dá para mudar por aqui ou no Discord, com !editar. O que for salvo por lá tem prioridade.
PAINEL_TITULO = """\
## <a:emoji_1432:1588288343521763451> Apoie o __Connect Club__
-# Escolha seu nível de apoio e aproveite vantagens especiais na comunidade."""

PAINEL_BOOSTER = """\
<@&1564125832350408795>
 <a:lucidanimed:1588288345748938935> Permissão para enviar **arquivos e links**.
 <a:lucidanimed:1588288345748938935> Uso de **figurinhas externas**.
 <a:lucidanimed:1588288345748938935> **25% de desconto** na compra de cargos.
 <a:lucidanimed:1588288345748938935> Permissão para abrir uma **call privada** para você e seus amigos."""

PAINEL_PREMIUM = """\
<@&1588242034471469168>
 <a:lucidanimed:1588288345748938935> **50% de desconto** na criação de cargos, famílias e calls privadas.
 <a:lucidanimed:1588288345748938935> Permissão para enviar **áudio**.
 <a:lucidanimed:1588288345748938935> Liberdade para **alterar o apelido**.
 <a:lucidanimed:1588288345748938935> Uso de **emojis externos**."""
# ─── FIM DOS TEXTOS ──────────────────────────────────────────────────────

TEXTOS = Mensagem(
    chave="vantagens",
    nome="Vantagens Booster",
    icone="💎",
    descricao="O painel de benefícios para apoiadores",
    campos={
        "titulo": Campo("Título", PAINEL_TITULO, obrigatorio=True, maximo=500),
        "booster": Campo("Vantagens do Booster", PAINEL_BOOSTER, "Se mudar o desconto, avise a equipe de vendas."),
        "premium": Campo("Vantagens do Contribuidor Premium", PAINEL_PREMIUM),
        "extra": Campo("Bloco extra", "", "Opcional. Vazio = não aparece."),
    },
)


def criar_painel_vantagens(imagem_url: str | None, textos: dict[str, str] | None = None) -> discord.ui.LayoutView:
    """Monta o painel de vantagens usando apenas Componentes V2."""
    textos = textos or TEXTOS.originais
    return criar_painel(*textos.values(), imagem_url=imagem_url, descricao="Booster — benefícios e vantagens")


class VantagensBooster(commands.Cog):
    """O painel só é enviado ou atualizado pelo comando !painel-vantagens."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._trava = asyncio.Lock()

    def editaveis(self) -> tuple[Editavel, ...]:
        return (Editavel(TEXTOS, lambda pessoa, textos: criar_painel_vantagens(None, textos), self._republicar),)

    async def _republicar(self, servidor: discord.Guild) -> str:
        if await self.database.get_panel_message_id(CANAL_BENEFICIOS_ID) is None:
            return "Use `!painel-vantagens` para publicar."
        canal = await buscar_canal(servidor, CANAL_BENEFICIOS_ID)
        if canal is not None and await self._publicar(canal):
            return f"O painel em <#{CANAL_BENEFICIOS_ID}> já foi atualizado."
        return f"Não consegui atualizar <#{CANAL_BENEFICIOS_ID}>. Confira minhas permissões e use `!painel-vantagens`."

    async def _publicar(self, canal: discord.TextChannel | discord.Thread) -> bool:
        layout = partial(criar_painel_vantagens, textos=self.database.textos.de(canal.guild.id, TEXTOS))
        async with self._trava:
            return await publicar_painel(canal, self.database, layout, atualizar=True)

    @commands.command(name="painel-vantagens")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def painel_vantagens(self, ctx: commands.Context) -> None:
        """Envia o painel ao canal de benefícios ou atualiza o que já está lá."""
        canal = await buscar_canal(ctx.guild, CANAL_BENEFICIOS_ID)
        if canal is not None and await self._publicar(canal):
            await responder(ctx, f"Painel de vantagens publicado em <#{CANAL_BENEFICIOS_ID}>.")
        else:
            await responder(
                ctx,
                f"Não consegui publicar em <#{CANAL_BENEFICIOS_ID}>. Preciso das permissões "
                "**Ver canal**, **Enviar mensagens**, **Anexar arquivos** e **Ver histórico**.",
            )
