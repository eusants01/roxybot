"""Painéis de apoio e registro automático de novos impulsos do Connect Club."""

import asyncio
import logging
from collections.abc import Callable

import discord
from discord.ext import commands

from ..database import Database
from ..utils.componentes import COR_ROXY, responder
from ..utils.envio import PASTA_BANNERS

log = logging.getLogger(__name__)

CANAL_IMPULSOS_ID = 1588246830645383360
CANAL_BENEFICIOS_ID = 1588280258669445274
BANNER = PASTA_BANNERS / "boosters.png"
DESTINOS = (
    (CANAL_IMPULSOS_ID, "mural de impulsos", "impulsos"),
    (CANAL_BENEFICIOS_ID, "painel de benefícios", "beneficios"),
)


def criar_painel_impulsos(imagem_url: str) -> discord.ui.LayoutView:
    """Cartão fixo de apresentação do mural de novos impulsos."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    cartao.add_item(
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(imagem_url, description="Banner Booster do Connect Club")
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "## ✨ Mural de impulsos\n"
            "Cada novo impulso no **Connect Club** será registrado aqui pela Roxy.\n"
            "Obrigado por fortalecer a comunidade e ajudar o clube a crescer! 💜"
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def criar_painel_beneficios(imagem_url: str) -> discord.ui.LayoutView:
    """Painel V2 com os dois níveis de apoio e suas vantagens."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    cartao.add_item(
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(imagem_url, description="Benefícios Booster do Connect Club")
        )
    )
    cartao.add_item(
        discord.ui.TextDisplay(
            "## 💜 Apoie o Connect Club\n"
            "Escolha seu nível de apoio e aproveite benefícios especiais na comunidade."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "<@&1588236911095316700>\n"
            "Impulsione o servidor para liberar:\n"
            " <a:lucidanimed:1588288345748938935> Permissão para enviar **arquivos e links**;\n"
            " <a:lucidanimed:1588288345748938935> Uso de **figurinhas externas**;\n"
            " <a:lucidanimed:1588288345748938935> **25% de desconto** na compra de cargos;\n"
            " <a:lucidanimed:1588288345748938935> Permissão para abrir uma **call privada** para você e seus amigos."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.TextDisplay(
            "<@&1588242034471469168>\n"
            "Inclui as vantagens do Booster e ainda oferece:\n"
            " <a:lucidanimed:1588288345748938935> **50% de desconto** na criação de cargos, famílias e calls privadas;\n"
            " <a:lucidanimed:1588288345748938935> Permissão para enviar **áudio**;\n"
            " <a:lucidanimed:1588288345748938935> Liberdade para **alterar o apelido**;\n"
            " <a:lucidanimed:1588288345748938935> Uso de **emojis externos**."
        )
    )
    cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        
        )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


def criar_registro_impulso(membro: discord.Member) -> discord.ui.LayoutView:
    """Cartão V2 para o evento de início de um novo impulso."""
    momento = int(membro.premium_since.timestamp()) if membro.premium_since else None
    quando = f"\n-# Registrado <t:{momento}:R>." if momento else ""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    cartao.add_item(
        discord.ui.Section(
            f"## ✨ Novo impulso!\n"
            f"{membro.mention} fortaleceu o **Connect Club**.\n"
            f"A Roxy registrou esse apoio. Obrigado por impulsionar a comunidade! 💜"
            f"{quando}",
            accessory=discord.ui.Thumbnail(
                membro.display_avatar.url,
                description=f"Avatar de {membro.display_name}",
            ),
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


class Boosters(commands.Cog):
    """Publica os painéis e anuncia quando um membro começa a impulsionar."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self._painel_lock = asyncio.Lock()

    async def _buscar_canal(
        self, canal_id: int
    ) -> discord.TextChannel | discord.Thread | None:
        canal = self.bot.get_channel(canal_id)
        if canal is None:
            try:
                canal = await self.bot.fetch_channel(canal_id)
            except discord.HTTPException:
                log.exception("Não foi possível acessar o canal %s", canal_id)
                return None
        if not isinstance(canal, (discord.TextChannel, discord.Thread)):
            log.error("O canal %s não aceita mensagens de texto", canal_id)
            return None
        return canal

    async def _publicar_painel(
        self,
        canal_id: int,
        criar_painel: Callable[[str], discord.ui.LayoutView],
        *,
        substituir: bool,
    ) -> bool:
        if not BANNER.is_file():
            log.error("Banner de Booster não encontrado: %s", BANNER)
            return False

        canal = await self._buscar_canal(canal_id)
        if canal is None:
            return False

        anterior = None
        mensagem_salva = await self.database.get_panel_message_id(canal_id)
        if mensagem_salva is not None:
            try:
                anterior = await canal.fetch_message(mensagem_salva)
            except discord.NotFound:
                anterior = None
            except discord.HTTPException:
                log.exception("Não foi possível localizar o painel salvo no canal %s", canal_id)
                return False
            if anterior is not None and not substituir:
                return True

        arquivo = discord.File(BANNER, filename="connect-club-boosters.png")
        try:
            nova = await canal.send(
                view=criar_painel(arquivo.uri),
                files=[arquivo],
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.exception("Falha ao publicar painel Booster no canal %s", canal_id)
            return False

        try:
            await self.database.save_panel_message_id(canal_id, nova.id)
        except Exception:
            log.exception("Painel enviado, mas não consegui salvar sua mensagem no banco")
            try:
                await nova.delete()
            except discord.HTTPException:
                log.exception("Não consegui remover o painel sem registro no banco")
            return False

        if anterior is not None:
            try:
                await anterior.delete()
            except discord.HTTPException:
                log.exception("Não consegui remover o painel antigo do canal %s", canal_id)
        return True

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Publica cada painel uma vez; o Postgres evita repetições após reinícios."""
        async with self._painel_lock:
            for canal_id, nome, chave in DESTINOS:
                try:
                    criar_painel = (
                        criar_painel_impulsos if chave == "impulsos" else criar_painel_beneficios
                    )
                    publicado = await self._publicar_painel(
                        canal_id,
                        criar_painel,
                        substituir=False,
                    )
                except Exception:
                    log.exception("Falha ao verificar o %s", nome)
                    continue
                if publicado:
                    log.info("Painel de %s verificado no canal %s", nome, canal_id)

    @commands.command(name="painel-boosters")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def publicar_paineis(self, ctx: commands.Context) -> None:
        """Atualiza o banner e as mensagens fixas nos dois canais de apoio."""
        resultados: list[str] = []
        async with self._painel_lock:
            for canal_id, nome, chave in DESTINOS:
                criar_painel = (
                    criar_painel_impulsos if chave == "impulsos" else criar_painel_beneficios
                )
                publicado = await self._publicar_painel(
                    canal_id,
                    criar_painel,
                    substituir=True,
                )
                status = "atualizado" if publicado else "não consegui atualizar"
                resultados.append(f"• <#{canal_id}> ({nome}): {status}.")

        await responder(ctx, "\n".join(resultados), titulo="Painéis de apoio")

    @commands.Cog.listener()
    async def on_member_update(self, antes: discord.Member, depois: discord.Member) -> None:
        """Registra apenas a transição de sem impulso para impulsionando."""
        if antes.premium_since is not None or depois.premium_since is None:
            return

        canal = depois.guild.get_channel_or_thread(CANAL_IMPULSOS_ID)
        if not isinstance(canal, (discord.TextChannel, discord.Thread)):
            return

        try:
            await canal.send(
                view=criar_registro_impulso(depois),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.exception("Falha ao registrar o impulso de %s", depois.id)

    @publicar_paineis.error
    async def publicar_paineis_error(
        self, ctx: commands.Context, erro: commands.CommandError
    ) -> None:
        if isinstance(erro, commands.MissingPermissions):
            await responder(ctx, "Só alguém com **Gerenciar Servidor** pode publicar os painéis.")
            return
        if isinstance(erro, commands.NoPrivateMessage):
            return
        log.error("Falha no comando !painel-boosters: %s", erro)
        await responder(ctx, "Ocorreu um erro ao publicar os painéis. Tente novamente.")
