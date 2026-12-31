"""Registro de novos impulsos e comando de teste do Booster."""

import asyncio
import logging

import discord
from discord.ext import commands

from ..database import Database
from ..utils.componentes import COR_ROXY, responder
from ..utils.envio import PASTA_BANNERS, buscar_canal
from ..utils.paineis_booster import publicar_painel_booster

log = logging.getLogger(__name__)
CANAL_IMPULSOS_ID = 1588246830645383360
BANNER_IMPULSO = PASTA_BANNERS / "impulso.png"


def criar_painel_impulsos(imagem_url: str) -> discord.ui.LayoutView:
    """Cartão V2 fixo que identifica o mural de impulsos."""
    cartao = discord.ui.Container(accent_color=COR_ROXY)
    cartao.add_item(
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(imagem_url, description="Booster — mural de impulsos")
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


def criar_notificacao_impulso(
    membro: discord.Member, *, imagem_url: str | None = None, teste: bool = False
) -> discord.ui.LayoutView:
    """Cria o cartão V2 de um impulso real ou de um teste identificado."""
    if teste:
        titulo = "## ╭・˚₊‧꒰ა 🧪 TESTE DE IMPULSO ໒꒱‧₊˚・╮"
        mensagem = (
            f"୨୧ {membro.mention}, este é o cartão de teste da Roxy!\n"
            "-# Este aviso é um teste; nenhum impulso real foi registrado."
        )
    else:
        momento = int(membro.premium_since.timestamp()) if membro.premium_since else None
        quando = f"\n-# Registrado <t:{momento}:R>." if momento else ""
        titulo = "## ╭・˚₊‧꒰ა ✦ NOVO IMPULSO ✦ ໒꒱‧₊˚・╮"
        mensagem = (
            f"୨୧ {membro.mention} fortaleceu o **CONNECT CLUB**!\n"
            "╰┈➤ O clube ganhou mais brilho com o seu apoio. 💜\n"
            "✧ A Roxy agradece por ajudar nossa comunidade a crescer!"
            f"{quando}"
        )

    cartao = discord.ui.Container(accent_color=COR_ROXY)
    if imagem_url:
        cartao.add_item(
            discord.ui.MediaGallery(
                discord.MediaGalleryItem(
                    imagem_url,
                    description="Roxy comemora um novo impulso no Connect Club",
                )
            )
        )
        cartao.add_item(discord.ui.Separator())
    cartao.add_item(
        discord.ui.Section(
            f"{titulo}\n{mensagem}",
            accessory=discord.ui.Thumbnail(
                membro.display_avatar.url,
                description=f"Avatar de {membro.display_name}",
            ),
        )
    )
    return discord.ui.LayoutView(timeout=None).add_item(cartao)


class NotificarBooster(commands.Cog):
    """Publica o mural, registra impulsos reais e oferece o teste de entrega."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self._painel_lock = asyncio.Lock()

    async def publicar_painel(self, *, substituir: bool) -> bool:
        async with self._painel_lock:
            publicado = await publicar_painel_booster(
                self.bot,
                self.database,
                CANAL_IMPULSOS_ID,
                criar_painel_impulsos,
                substituir=substituir,
            )
        if not publicado:
            log.warning("O painel do mural não foi publicado no canal %s", CANAL_IMPULSOS_ID)
        return publicado

    async def enviar_notificacao(self, membro: discord.Member, *, teste: bool = False) -> bool:
        canal = await buscar_canal(membro.guild, CANAL_IMPULSOS_ID)
        if canal is None:
            return False
        arquivo = None
        imagem_url = None
        if BANNER_IMPULSO.is_file():
            arquivo = discord.File(BANNER_IMPULSO, filename=BANNER_IMPULSO.name)
            imagem_url = f"attachment://{arquivo.filename}"
        else:
            log.error("Banner de impulso não encontrado: %s", BANNER_IMPULSO)
        try:
            await canal.send(
                view=criar_notificacao_impulso(
                    membro, imagem_url=imagem_url, teste=teste
                ),
                files=[arquivo] if arquivo is not None else [],
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception:
            log.exception("Falha ao enviar notificação Booster no canal %s", CANAL_IMPULSOS_ID)
            return False
        return True

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Publica o cabeçalho do mural uma vez, sem duplicar após reconexões."""
        try:
            await self.publicar_painel(substituir=False)
        except Exception:
            log.exception("Falha ao verificar o painel do mural de impulsos")

    @commands.Cog.listener()
    async def on_member_update(self, antes: discord.Member, depois: discord.Member) -> None:
        """Registra quando o membro passa de sem impulso para impulsionando."""
        if antes.premium_since is not None or depois.premium_since is None:
            return
        await self.enviar_notificacao(depois)

    @commands.command(name="teste-booster")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    @commands.cooldown(1, 5.0, commands.BucketType.user)
    async def teste_booster(
        self, ctx: commands.Context, membro: discord.Member | None = None
    ) -> None:
        """Envia um teste real ao canal de impulsos, marcado claramente como teste."""
        alvo = membro or ctx.author
        enviado = await self.enviar_notificacao(alvo, teste=True)
        resposta = (
            "Teste real enviado no canal de impulsos. A mensagem está identificada como teste."
            if enviado
            else "Não consegui enviar. Confira o canal configurado e as permissões da Roxy."
        )
        await responder(ctx, resposta, titulo="Teste do Booster")

    @teste_booster.error
    async def teste_booster_error(
        self, ctx: commands.Context, erro: commands.CommandError
    ) -> None:
        if isinstance(erro, commands.CommandOnCooldown):
            await responder(ctx, f"Aguarde **{max(1, round(erro.retry_after))}s** para testar novamente.")
            return
        if isinstance(erro, commands.MissingPermissions):
            await responder(ctx, "Só alguém com **Gerenciar Servidor** pode testar o Booster.")
            return
        if isinstance(erro, commands.NoPrivateMessage):
            return
        if isinstance(erro, commands.BadArgument):
            await responder(ctx, "Não reconheci esse membro. Mencione alguém do servidor.")
            return
        log.error("Falha no comando !teste-booster: %s", erro)
        await responder(ctx, "O teste do Booster falhou. Tente novamente.")
