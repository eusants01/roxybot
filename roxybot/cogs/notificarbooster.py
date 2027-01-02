"""Registro de novos impulsos e comando de teste do Booster."""

import asyncio
import logging
from functools import partial

import discord
from discord.ext import commands

from ..database import Database
from ..equipe import CANAL_GERENCIA_ID
from ..textos import Campo, Editavel, Mensagem
from ..utils.componentes import COR_ROXY, criar_aviso, criar_painel, responder
from ..utils.envio import buscar_canal, preencher
from ..utils.paineis_booster import BANNER_BOOSTERS, publicar_painel

log = logging.getLogger(__name__)
CANAL_IMPULSOS_ID = 1588246830645383360


# ─── TEXTOS PARA EDITAR ──────────────────────────────────────────────────
# Dá para mudar por aqui ou no Discord, com !editar. O que for salvo por lá tem prioridade.
MURAL = """\
## ✨ Mural de impulsos
Cada novo impulso no **Connect Club** será registrado aqui pela Roxy.
Obrigado por fortalecer a comunidade e ajudar o clube a crescer! 💜"""

# {user} menciona quem impulsionou, {user_name} é o nome e {quando} é há quanto tempo.
IMPULSO_TITULO = "## ╭・˚₊‧꒰ა ✦ NOVO IMPULSO ✦ ໒꒱‧₊˚・╮"
IMPULSO = """\
୨୧ {user} fortaleceu o **CONNECT CLUB**!
╰┈➤ O clube ganhou mais brilho com o seu apoio. 💜
✧ A Roxy agradece por ajudar nossa comunidade a crescer!
-# Registrado {quando}."""
# ─── FIM DOS TEXTOS ──────────────────────────────────────────────────────

TEXTOS_MURAL = Mensagem(
    chave="mural",
    nome="Mural de impulsos",
    icone="📌",
    descricao="O cartão fixo do mural",
    campos={"texto": Campo("Texto do mural", MURAL, obrigatorio=True)},
)
TEXTOS_IMPULSO = Mensagem(
    chave="impulso",
    nome="Novo impulso",
    icone="🚀",
    descricao="Quando alguém impulsiona o servidor",
    marcadores=("user", "user_name", "server", "member_count", "quando"),
    campos={
        "titulo": Campo("Título", IMPULSO_TITULO, curto=True, obrigatorio=True, maximo=150),
        "mensagem": Campo("Mensagem", IMPULSO, "{user} menciona a pessoa. {quando} é há quanto tempo.", obrigatorio=True),
    },
)


def criar_painel_impulsos(imagem_url: str | None, textos: dict[str, str] | None = None) -> discord.ui.LayoutView:
    """Cartão V2 fixo que identifica o mural de impulsos."""
    textos = textos or TEXTOS_MURAL.originais
    return criar_painel(textos["texto"], imagem_url=imagem_url, descricao="Booster — mural de impulsos")


def criar_notificacao_impulso(
    membro: discord.Member, *, imagem_url: str | None = None, teste: bool = False, textos: dict[str, str] | None = None
) -> discord.ui.LayoutView:
    """Cria o cartão V2 de um impulso. O de teste sai igual, com um aviso no fim."""
    textos = textos or TEXTOS_IMPULSO.originais
    momento = int((membro.premium_since or discord.utils.utcnow()).timestamp())
    titulo = preencher(textos["titulo"], membro)
    mensagem = preencher(textos["mensagem"], membro).replace("{quando}", f"<t:{momento}:R>")
    if teste:
        mensagem += "\n-# 🧪 Este aviso é um teste; nenhum impulso real foi registrado."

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
    """Mantém o mural, registra impulsos reais e oferece o teste de entrega."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self._trava = asyncio.Lock()

    async def enviar(self, membro: discord.Member, *, teste: bool = False) -> bool:
        """Envia o aviso de impulso. Sem o banner, o aviso sai só com o texto."""
        canal = await buscar_canal(membro.guild, CANAL_IMPULSOS_ID)
        if canal is None:
            return False
        arquivos = []
        if BANNER_BOOSTERS.is_file():
            arquivos.append(discord.File(BANNER_BOOSTERS))
        else:
            log.error("Banner Booster não encontrado: %s", BANNER_BOOSTERS)
        imagem_url = f"attachment://{BANNER_BOOSTERS.name}" if arquivos else None
        try:
            await canal.send(
                view=criar_notificacao_impulso(
                    membro, imagem_url=imagem_url, teste=teste, textos=self.database.textos.de(membro.guild.id, TEXTOS_IMPULSO)
                ),
                files=arquivos,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.exception("Falha ao avisar o impulso no canal %s", CANAL_IMPULSOS_ID)
            return False
        return True

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Publica o cabeçalho do mural uma única vez. Se alguém apagar, ele não volta."""
        canal = self.bot.get_channel(CANAL_IMPULSOS_ID)
        if not isinstance(canal, discord.TextChannel):
            log.error("Mural de impulsos (%s) indisponível. Confira o ID e o acesso.", CANAL_IMPULSOS_ID)
            return
        await self._mural(canal, atualizar=False)

    async def _mural(self, canal: discord.TextChannel | discord.Thread, *, atualizar: bool) -> bool:
        layout = partial(criar_painel_impulsos, textos=self.database.textos.de(canal.guild.id, TEXTOS_MURAL))
        async with self._trava:
            return await publicar_painel(canal, self.database, layout, atualizar=atualizar)

    def editaveis(self) -> tuple[Editavel, ...]:
        return (
            Editavel(TEXTOS_MURAL, lambda pessoa, textos: criar_painel_impulsos(None, textos), self._republicar),
            Editavel(TEXTOS_IMPULSO, lambda pessoa, textos: criar_notificacao_impulso(pessoa, textos=textos), self._no_ar),
        )

    async def _republicar(self, servidor: discord.Guild) -> str:
        canal = await buscar_canal(servidor, CANAL_IMPULSOS_ID)
        if canal is not None and await self._mural(canal, atualizar=True):
            return f"O mural em <#{CANAL_IMPULSOS_ID}> já foi atualizado."
        return f"Não consegui atualizar <#{CANAL_IMPULSOS_ID}>. Confira minhas permissões nele."

    async def _no_ar(self, servidor: discord.Guild) -> str:
        return "Já vale para o próximo impulso. Para ver no canal, use `!teste-booster`."

    @commands.Cog.listener()
    async def on_member_update(self, antes: discord.Member, depois: discord.Member) -> None:
        """Comemora quem começa a impulsionar e avisa a gerência quando alguém para."""
        if antes.premium_since is None and depois.premium_since is not None:
            await self.enviar(depois)
        elif antes.premium_since is not None and depois.premium_since is None:
            await self._avisar_fim(depois)

    @staticmethod
    async def _avisar_fim(membro: discord.Member) -> None:
        """Só para a gerência: ninguém é cobrado em público por parar de impulsionar."""
        canal = await buscar_canal(membro.guild, CANAL_GERENCIA_ID)
        if canal is None:
            return
        aviso = f"💔 {membro.mention} (`{membro.name}`) parou de impulsionar. Vale conferir os cargos e as vantagens."
        try:
            await canal.send(view=criar_aviso(aviso), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.exception("Não consegui avisar a gerência sobre o fim de um impulso")

    @commands.command(name="teste-booster")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def testar_booster(
        self, ctx: commands.Context, membro: discord.Member = commands.Author
    ) -> None:
        """Envia ao mural um aviso identificado como teste."""
        if await self.enviar(membro, teste=True):
            await responder(ctx, f"Teste enviado em <#{CANAL_IMPULSOS_ID}>.")
        else:
            await responder(
                ctx,
                f"Não consegui enviar em <#{CANAL_IMPULSOS_ID}>. Confira minhas permissões nele.",
            )
