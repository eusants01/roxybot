"""Storeclub: vitrine, pedidos privados, cupons, registro de vendas e testes."""

import asyncio
import logging
import re
import time
from functools import partial

import discord
from discord.ext import commands, tasks

from ..database import Database
from ..equipe import (
    CANAL_AVALIACOES_ID,
    CANAL_GERENCIA_ID,
    CANAL_LOJA_ID,
    CANAL_PROMOCOES_ID,
    CANAL_VENDAS_ID,
    CATEGORIA_LOJA_ID,
    CHEFES,
)
from ..loja.banco import ABERTO, CANCELADO, CONCLUIDO, DIA, Loja
from ..loja.cartoes import (
    MAX_CUPONS,
    MAX_PRODUTOS,
    OUTRO,
    BotaoLoja,
    FormularioAvaliar,
    FormularioCompra,
    FormularioConfirmar,
    FormularioCupom,
    FormularioEscolher,
    FormularioProduto,
    FormularioUsarCupom,
    cartao,
    cartao_avaliacao,
    cartao_encerrado,
    cartao_gestao,
    cartao_pedido,
    cartao_registro,
    lista_de_cupons,
    lista_de_produtos,
    texto_resumo,
    texto_seguro,
)
from ..loja.dinheiro import com_desconto, ler_reais, reais
from ..loja.equipe import CARGO_CHEFE_VENDAS_ID, CARGO_VENDEDOR_ID, e_gestor, e_vendedor, vantagem_de
from ..models import LojaPedido
from ..utils.componentes import COR_ROXY, criar_aviso, responder
from ..utils.envio import PASTA_BANNERS, buscar_canal
from ..utils.membros import simplificar
from ..utils.paineis_booster import publicar_painel
from ..utils.transcricao import transcrever

log = logging.getLogger(__name__)

# ─── TEXTOS EDITÁVEIS DA STORECLUB ───────────────────────────────────────
BANNER_STORECLUB = PASTA_BANNERS / "storeclub.png"

PAINEL_TITULO = "<a:emoji_1432:1588288343521763451> STORECLUB"
PAINEL_SUBTITULO = "-# Sua próxima descoberta começa aqui."
# Cada bloco vira uma seção, separada por uma linha.
PAINEL_BLOCOS = (
    "<a:lucidanimed:1588288345748938935> Explore a vitrine do **Connect Club** e encontre algo com a sua cara.",
    "**Como comprar**\n"
    "<a:lucidanimed:1588288345748938935> Toque em **Comprar** para enviar um pedido privado à equipe.\n"
    "<a:lucidanimed:1588288345748938935> Toque em **Cupom** para consultar os descontos ativos.",
)
PAINEL_NOTA = "-# Cada cupom pode ser usado uma vez por pessoa."
PAINEL_COR = COR_ROXY

BOTAO_COMPRAR_TEXTO = "Comprar"
BOTAO_COMPRAR_EMOJI = "<:bolsadedinheiro:1588743597161709621>"
BOTAO_CUPOM_TEXTO = "Cupom"
BOTAO_CUPOM_EMOJI = "<:pureza_g:1588743598742966393>"
FORMULARIO_TITULO = "Pedido de compra"

# Criado só na primeira vez que a loja liga. Depois, quem manda é o !painel-cupons.
PRIMEIRO_CUPOM = ("STORECLUB5", 5)

# Pedido que ninguém assumiu depois deste tempo: a equipe é chamada mais uma vez.
COBRAR_EQUIPE = 6 * 3600
# Contra quem abre e cancela pedidos só para incomodar a equipe.
PEDIDOS_POR_HORA = 3

CODIGO = re.compile(r"[A-Z0-9_-]{3,20}")
SEM_MENCOES = discord.AllowedMentions.none()


def painel_da_loja(imagem_url: str | None, *, com_produtos: bool = False, emojis: bool = True) -> discord.ui.LayoutView:
    """Mesmo desenho dos painéis de booster e parcerias."""
    caixa = discord.ui.Container(accent_color=PAINEL_COR)
    if imagem_url:
        banner = discord.MediaGalleryItem(imagem_url, description="Roxy apresenta a vitrine Storeclub")
        caixa.add_item(discord.ui.MediaGallery(banner))
    caixa.add_item(discord.ui.TextDisplay(f"## {PAINEL_TITULO}\n{PAINEL_SUBTITULO}"))
    for bloco in PAINEL_BLOCOS:
        caixa.add_item(discord.ui.Separator())
        caixa.add_item(discord.ui.TextDisplay(bloco))
    caixa.add_item(discord.ui.Separator())
    caixa.add_item(discord.ui.TextDisplay(PAINEL_NOTA))
    botoes = [
        BotaoLoja("comprar", rotulo=BOTAO_COMPRAR_TEXTO, icone=BOTAO_COMPRAR_EMOJI if emojis else ""),
        BotaoLoja("cupom", rotulo=BOTAO_CUPOM_TEXTO, icone=BOTAO_CUPOM_EMOJI if emojis else ""),
    ]
    if com_produtos:
        botoes.append(BotaoLoja("produtos"))
    caixa.add_item(discord.ui.ActionRow(*botoes))
    return discord.ui.LayoutView(timeout=None).add_item(caixa)


def exigir_gestor(ctx: commands.Context) -> bool:
    if ctx.guild is None:
        raise commands.NoPrivateMessage
    if not e_gestor(ctx.author):
        raise commands.CheckFailure(f"Isso é só com o **Sants**, o **Queiroz** ou <@&{CARGO_CHEFE_VENDAS_ID}>.")
    return True


def exigir_painel(ctx: commands.Context) -> bool:
    if ctx.guild is None:
        raise commands.NoPrivateMessage
    if not (e_gestor(ctx.author) or ctx.author.guild_permissions.manage_guild):
        raise commands.MissingPermissions(["manage_guild"])
    return True


class Storeclub(commands.Cog):
    """Vitrine pública, pedidos em canais privados e gestão da loja."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.database = database
        self.loja = Loja(database)
        # Canais com pedido aberto, para não consultar o banco a cada mensagem do servidor.
        self.pedidos: set[int] = set()
        # Um pedido ou cupom por vez: impede dois cliques de passarem do limite juntos.
        self._trava = asyncio.Lock()
        self._vitrine = asyncio.Lock()
        self._gestao = asyncio.Lock()

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(BotaoLoja)
        self.pedidos = {pedido.channel_id for pedido in await self.loja.abertos()}
        self.rotina.start()

    async def cog_unload(self) -> None:
        self.rotina.cancel()
        self.bot.remove_dynamic_items(BotaoLoja)

    def e_pedido(self, canal_id: int) -> bool:
        return canal_id in self.pedidos

    # Vitrine ---------------------------------------------------------------------
    async def _publicar_vitrine(self, canal: discord.TextChannel | discord.Thread) -> bool:
        com_produtos = bool(await self.loja.produtos(canal.guild.id))
        async with self._vitrine:
            # O Discord recusa a mensagem inteira se um emoji de botão foi apagado: aí vão os comuns.
            for emojis in (True, False):
                layout = partial(painel_da_loja, com_produtos=com_produtos, emojis=emojis)
                if await publicar_painel(canal, self.database, layout, atualizar=True, banner=BANNER_STORECLUB):
                    return True
        return False

    @commands.command(name="painel-storeclub")
    @commands.check(exigir_painel)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def painel_storeclub(self, ctx: commands.Context) -> None:
        """Envia a vitrine ao canal da loja ou atualiza a que já está lá."""
        canal = await buscar_canal(ctx.guild, CANAL_LOJA_ID)
        if canal is None or not await self._publicar_vitrine(canal):
            await responder(
                ctx,
                f"Não consegui publicar em <#{CANAL_LOJA_ID}>. Preciso de **Ver canal**, **Enviar mensagens**, "
                "**Anexar arquivos** e **Ver histórico**.",
            )
            return
        await self._garantir_cupom(ctx.guild)
        problemas = [texto for bom, texto in self._conferir(ctx.guild) if not bom]
        await responder(
            ctx, f"Painel da Storeclub publicado em <#{CANAL_LOJA_ID}>." + "".join(f"\n⚠️ {texto}" for texto in problemas)
        )

    async def _garantir_cupom(self, servidor: discord.Guild) -> None:
        await self.loja.criar_primeiro_cupom(servidor.id, *PRIMEIRO_CUPOM)

    def _conferir(self, servidor: discord.Guild) -> list[tuple[bool, str]]:
        """Cada item que a loja precisa para funcionar, e se está certo."""
        eu, itens = servidor.me, []
        itens.append(
            (BANNER_STORECLUB.is_file(), "Banner `assets/banners/storeclub.png`: se faltar, rode `git add -A`, commit e push.")
        )
        for canal_id, nome in (
            (CANAL_LOJA_ID, "vitrine"), (CANAL_VENDAS_ID, "registro de vendas"),
            (CANAL_PROMOCOES_ID, "promoções"), (CANAL_AVALIACOES_ID, "avaliações"),
        ):
            canal = servidor.get_channel(canal_id)
            la = canal.permissions_for(eu) if canal else discord.Permissions.none()
            certo = la.view_channel and la.send_messages and la.attach_files and la.read_message_history
            itens.append(
                (certo, f"<#{canal_id}> ({nome}): **Ver canal**, **Enviar mensagens**, **Anexar arquivos** e **Ver histórico**.")
            )
        vendas = servidor.get_channel(CANAL_VENDAS_ID)
        if vendas is not None:
            fechado = not vendas.permissions_for(servidor.default_role).view_channel
            itens.append((fechado, f"<#{CANAL_VENDAS_ID}> fechado para os membros: lá aparecem cliente e valor."))
        itens.append(
            (isinstance(servidor.get_channel(CATEGORIA_LOJA_ID), discord.CategoryChannel), "Categoria da loja visível para mim.")
        )
        minhas = eu.guild_permissions
        itens += [
            (minhas.manage_channels, "**Gerenciar canais**: para abrir os pedidos."),
            (minhas.manage_roles, "**Gerenciar cargos**: para fechar a escrita em pedidos encerrados."),
            (minhas.external_emojis, "**Usar emojis externos**: para os emojis dos cartões."),
        ]
        for cargo_id in (CARGO_VENDEDOR_ID, CARGO_CHEFE_VENDAS_ID):
            cargo = servidor.get_role(cargo_id)
            avisa = cargo is not None and (cargo.mentionable or minhas.mention_everyone)
            itens.append((avisa, f"<@&{cargo_id}>: existe e eu consigo avisar a equipe (cargo mencionável ou **Mencionar everyone**)."))
        return itens

    # Botões ----------------------------------------------------------------------
    async def apertou(self, interaction: discord.Interaction, acao: str, id_: int) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        servidor, pessoa = interaction.guild, interaction.user
        if acao == "comprar":
            await self._abrir_formulario(interaction)
        elif acao == "cupom":
            cupons = lista_de_cupons(await self.loja.cupons(servidor.id, so_publicos=True))
            texto = f"{cupons}\n\nInforme o código no pedido. Ele fica reservado durante o atendimento e só é gasto com a compra confirmada."
            await self._mostrar(interaction, "🎟️ Cupons da Storeclub", texto if cupons else "Nenhum cupom ativo agora. Fique de olho nas promoções!")
        elif acao == "produtos":
            lista = lista_de_produtos(await self.loja.produtos(servidor.id))
            await self._mostrar(interaction, "📦 Produtos", lista or "Ainda não há produtos na lista. Toque em **Comprar** e conte o que procura.")
        elif acao in ("novocupom", "tiracupom", "divulgar", "novoproduto", "tiraproduto"):
            if e_gestor(pessoa):
                await self._gerir(interaction, acao)
            else:
                await _dizer(interaction, f"Esse painel é só do **Sants**, do **Queiroz** e de <@&{CARGO_CHEFE_VENDAS_ID}>.")
        else:
            await self._no_pedido(interaction, acao, id_)

    async def _mostrar(self, interaction: discord.Interaction, titulo: str, texto: str) -> None:
        await interaction.response.send_message(view=cartao(titulo, texto), ephemeral=True, allowed_mentions=SEM_MENCOES)

    async def _no_pedido(self, interaction: discord.Interaction, acao: str, id_: int) -> None:
        pedido, pessoa = await self.loja.pedido(id_), interaction.user
        if pedido is None or pedido.guild_id != interaction.guild.id:
            await _dizer(interaction, "Não encontrei esse pedido.")
            return
        cliente, equipe = pedido.user_id == pessoa.id, e_vendedor(pessoa)
        if not equipe and not (cliente and acao in ("cancelar", "aplicar", "avaliar")):
            await _dizer(interaction, "Esse botão é da equipe de vendas.")
        elif acao == "avaliar":
            if not cliente:
                await _dizer(interaction, "Só quem comprou pode avaliar.")
            elif pedido.status != CONCLUIDO or pedido.nota:
                await _dizer(interaction, "Essa compra já foi avaliada." if pedido.nota else "Dá para avaliar depois da compra confirmada.")
            else:
                await interaction.response.send_modal(FormularioAvaliar(self, id_))
        elif acao == "apagar":
            await self._apagar(interaction, pedido)
        elif pedido.status != ABERTO:
            await _dizer(interaction, "Esse pedido já foi encerrado.")
        elif acao == "aplicar":
            await interaction.response.send_modal(FormularioUsarCupom(self, id_))
        elif acao == "cancelar":
            await interaction.response.defer(ephemeral=True, thinking=True)
            fechou = await self.encerrar(pedido, CANCELADO, f"Cancelado por {pessoa.mention}.")
            await _dizer(interaction, "Pedido cancelado." if fechou else "Esse pedido já foi encerrado.")
        elif cliente and not pedido.teste and pessoa.id not in CHEFES:
            await _dizer(interaction, "Você não pode atender a própria compra.")
        elif acao == "assumir":
            await self._assumir(interaction, pedido)
        else:
            await interaction.response.send_modal(FormularioConfirmar(self, pedido))

    # Abrir pedido ----------------------------------------------------------------
    async def _impedimento(self, servidor: discord.Guild, pessoa: discord.Member) -> str:
        for pedido in await self.loja.abertos(servidor.id, pessoa.id):
            if servidor.get_channel(pedido.channel_id) is not None:
                return f"Você já tem um pedido em andamento: <#{pedido.channel_id}>"
        if not e_vendedor(pessoa) and await self.loja.recentes(servidor.id, pessoa.id, int(time.time()) - 3600) >= PEDIDOS_POR_HORA:
            return "Você abriu vários pedidos agora há pouco. Espere um pouquinho e tente de novo."
        return ""

    async def _abrir_formulario(self, interaction: discord.Interaction) -> None:
        if motivo := await self._impedimento(interaction.guild, interaction.user):
            await _dizer(interaction, motivo)
            return
        produtos = await self.loja.produtos(interaction.guild.id)
        await interaction.response.send_modal(FormularioCompra(self, FORMULARIO_TITULO, produtos))

    async def criar_pedido(self, interaction: discord.Interaction, *, escolha: str, detalhes: str, cupom: str) -> None:
        nome, preco = detalhes, None
        if escolha != OUTRO:
            produto = await self.loja.produto(interaction.guild.id, int(escolha))
            if produto is None:
                await _dizer(interaction, "Esse produto acabou de sair da lista. Escolha outro, por favor.")
                return
            nome, preco = produto.nome, produto.preco
        elif len(detalhes) < 3:
            await _dizer(interaction, "Você escolheu **Outro pedido**: conte no campo **Detalhes** o que quer comprar.")
            return
        else:
            # Sem produto da lista, o começo do texto é o nome. O resto continua nos detalhes.
            nome, detalhes = detalhes[:120], detalhes if len(detalhes) > 120 else ""
        await interaction.response.defer(ephemeral=True, thinking=True)
        await _dizer(interaction, await self.abrir(interaction.user, nome, detalhes, preco, cupom))

    async def abrir(
        self, cliente: discord.Member, produto: str, detalhes: str, preco: int | None, cupom: str, *, teste: bool = False
    ) -> str:
        """Cria o canal privado, reserva o cupom e chama a equipe. Devolve a resposta para quem pediu."""
        servidor = cliente.guild
        async with self._trava:
            if motivo := await self._impedimento(servidor, cliente):
                return motivo
            pedido = await self.loja.abrir(servidor.id, cliente.id, 0, produto, detalhes, preco, teste=teste)
            canal = None
            try:
                categoria = servidor.get_channel(CATEGORIA_LOJA_ID)
                canal = await servidor.create_text_channel(
                    f"{'teste' if teste else 'pedido'}-{pedido.id:04}-{simplificar(cliente.display_name).replace(' ', '-')[:40]}",
                    category=categoria if isinstance(categoria, discord.CategoryChannel) else None,
                    overwrites=_permissoes(servidor, cliente),
                    topic=f"Pedido #{pedido.id} da Storeclub",
                    reason=f"Pedido #{pedido.id} da Storeclub",
                )
                await self.loja.atualizar(pedido.id, channel_id=canal.id)
                self.pedidos.add(canal.id)
                aviso = await self._reservar(pedido, canal.id, cupom)
                pedido = await self.loja.pedido(pedido.id)
                tem_banner = BANNER_STORECLUB.is_file()
                mensagem = await canal.send(
                    view=cartao_pedido(
                        pedido, aviso=aviso, vantagem=vantagem_de(cliente), chamar=not teste,
                        imagem_url=f"attachment://{BANNER_STORECLUB.name}" if tem_banner else None,
                    ),
                    files=[discord.File(BANNER_STORECLUB)] if tem_banner else [],
                    allowed_mentions=discord.AllowedMentions(
                        everyone=False, users=[cliente],
                        roles=[discord.Object(CARGO_VENDEDOR_ID), discord.Object(CARGO_CHEFE_VENDAS_ID)],
                    ),
                )
                await self.loja.atualizar(pedido.id, cartao_id=mensagem.id)
            except discord.HTTPException as erro:
                log.exception("Não consegui abrir o pedido %s", pedido.id)
                await self._desfazer(pedido.id, canal)
                if "Maximum number of channels" in erro.text:
                    return "A loja está cheia de pedidos agora, e o Discord não deixa abrir mais canais. Avise a equipe, por favor."
                return "Não consegui abrir o seu pedido. Avise a equipe: me falta **Gerenciar canais** ou acesso à categoria da loja."
        return f"Pedido **#{pedido.id}** aberto: {canal.mention}" + (f"\n{aviso}" if aviso else "")

    async def _desfazer(self, id_: int, canal: discord.TextChannel | None) -> None:
        await self.loja.encerrar(await self.loja.pedido(id_), CANCELADO)
        if canal is None:
            return
        self.pedidos.discard(canal.id)
        try:
            await canal.delete(reason="Pedido que não chegou a abrir")
        except discord.HTTPException:
            log.warning("Sobrou o canal %s de um pedido que não abriu.", canal.id)

    async def _reservar(self, pedido: LojaPedido, canal_id: int, codigo: str) -> str:
        """Prende o cupom ao pedido. Só funciona com a trava em mãos."""
        codigo = codigo.strip().upper()
        if not codigo:
            return ""
        visivel = discord.utils.escape_markdown(codigo[:32])
        problema = await self.loja.problema_do_cupom(pedido.guild_id, pedido.user_id, codigo)
        cupom = await self.loja.cupom(pedido.guild_id, codigo)
        if problema or cupom is None or not await self.loja.reservar(pedido.guild_id, pedido.user_id, codigo, canal_id):
            return f"⚠️ Não apliquei **{visivel}**: {problema or 'esse cupom já está em uso'}. O pedido segue sem desconto."
        await self.loja.atualizar(pedido.id, cupom=codigo, desconto=cupom.desconto)
        return f"🎟️ Cupom `{codigo}` reservado: **{cupom.desconto}% de desconto**. Ele só é gasto com a compra confirmada."

    async def aplicar_cupom(self, interaction: discord.Interaction, id_: int, codigo: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self._trava:
            pedido = await self.loja.pedido(id_)
            if pedido.status != ABERTO or pedido.cupom:
                await _dizer(interaction, "Esse pedido já tem um cupom." if pedido.cupom else "Esse pedido já foi encerrado.")
                return
            aviso = await self._reservar(pedido, pedido.channel_id, codigo)
        await self._atualizar_cartao(interaction.guild, id_)
        await _dizer(interaction, aviso or "Escreva o código do cupom.")

    # Atender ---------------------------------------------------------------------
    async def _assumir(self, interaction: discord.Interaction, pedido: LojaPedido) -> None:
        if pedido.vendedor_id is not None:
            await _dizer(interaction, f"Esse pedido já está com <@{pedido.vendedor_id}>.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.loja.atualizar(pedido.id, vendedor_id=interaction.user.id)
        await self._atualizar_cartao(interaction.guild, pedido.id)
        canal = interaction.guild.get_channel(pedido.channel_id)
        if canal is not None:
            await canal.send(
                view=criar_aviso(f"<@{pedido.user_id}>, {interaction.user.mention} vai cuidar do seu pedido."),
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(pedido.user_id)]),
            )
        await _dizer(interaction, "É com você. Depois de conferir o pagamento, toque em **Confirmar compra**.")

    async def confirmar(self, interaction: discord.Interaction, id_: int, texto: str) -> None:
        valor = ler_reais(texto)
        if valor is None:
            await _dizer(interaction, "Não entendi esse valor. Escreva como `25` ou `25,90` e confirme de novo.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        pedido = await self.loja.pedido(id_)
        vendedor = pedido.vendedor_id or interaction.user.id
        fechou = await self.encerrar(
            pedido, CONCLUIDO, f"Confirmado por {interaction.user.mention}.", valor=valor, vendedor_id=vendedor
        )
        await _dizer(interaction, f"Venda de **{reais(valor)}** registrada." if fechou else "Esse pedido já foi encerrado.")

    async def encerrar(self, pedido: LojaPedido, status: str, quem: str, **valores) -> bool:
        if not await self.loja.encerrar(pedido, status, **valores):
            return False
        self.pedidos.discard(pedido.channel_id)
        pedido = await self.loja.pedido(pedido.id)
        servidor = self.bot.get_guild(pedido.guild_id)
        if servidor is None:
            return True
        canal = servidor.get_channel(pedido.channel_id)
        if canal is not None:
            try:
                await canal.send(
                    view=cartao_encerrado(pedido, quem),
                    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(pedido.user_id)]),
                )
            except discord.HTTPException:
                log.exception("Não consegui avisar o fim do pedido %s", pedido.id)
            await self._trocar_cartao(canal, pedido, cartao("Atendimento encerrado", "O resumo está no fim do canal."), [])
            await self._fechar_escrita(canal, pedido.user_id)
        await self._registrar(servidor, canal, pedido)
        return True

    async def _fechar_escrita(self, canal: discord.TextChannel, pessoa_id: int) -> None:
        membro = canal.guild.get_member(pessoa_id)
        if membro is None or e_vendedor(membro):
            return
        regras = canal.overwrites_for(membro)
        regras.update(send_messages=False)
        try:
            await canal.set_permissions(membro, overwrite=regras)
        except discord.HTTPException:
            log.warning("Falta **Gerenciar cargos**: o pedido encerrado continua aberto para escrita.")

    async def _registrar(self, servidor: discord.Guild, canal: discord.TextChannel | None, pedido: LojaPedido) -> None:
        """A venda vai para o canal de registros. A conversa só vai para onde o cliente não enxerga."""
        destino = await buscar_canal(servidor, CANAL_VENDAS_ID)
        try:
            if destino is not None:
                await destino.send(view=cartao_registro(pedido), allowed_mentions=SEM_MENCOES)
            if canal is None:
                return
            if destino is None or self._aberto_a_membros(destino, pedido.user_id):
                destino = await buscar_canal(servidor, CANAL_GERENCIA_ID)
            if destino is not None:
                nome = f"pedido-{pedido.id}.txt"
                await destino.send(
                    view=cartao(f"📄 Conversa do pedido #{pedido.id}", arquivo=nome),
                    file=await transcrever(canal, nome), allowed_mentions=SEM_MENCOES,
                )
        except discord.HTTPException:
            log.exception("Não consegui registrar o pedido %s em %s", pedido.id, CANAL_VENDAS_ID)

    def _aberto_a_membros(self, canal: discord.TextChannel | discord.Thread, cliente_id: int = 0) -> bool:
        if canal.permissions_for(canal.guild.default_role).view_channel:
            return True
        cliente = canal.guild.get_member(cliente_id)
        return cliente is not None and not e_vendedor(cliente) and canal.permissions_for(cliente).view_channel

    async def _atualizar_cartao(self, servidor: discord.Guild, id_: int) -> None:
        pedido = await self.loja.pedido(id_)
        canal = servidor.get_channel(pedido.channel_id)
        if canal is None:
            return
        cliente = servidor.get_member(pedido.user_id)
        tem_banner = BANNER_STORECLUB.is_file()
        view = cartao_pedido(
            pedido, vantagem=vantagem_de(cliente) if cliente else "",
            imagem_url=f"attachment://{BANNER_STORECLUB.name}" if tem_banner else None,
        )
        await self._trocar_cartao(canal, pedido, view, [discord.File(BANNER_STORECLUB)] if tem_banner else [])

    async def _trocar_cartao(
        self, canal: discord.TextChannel, pedido: LojaPedido, view: discord.ui.LayoutView, arquivos: list[discord.File]
    ) -> None:
        if pedido.cartao_id is None:
            return
        try:
            await canal.get_partial_message(pedido.cartao_id).edit(view=view, attachments=arquivos, allowed_mentions=SEM_MENCOES)
        except discord.HTTPException:
            log.warning("Não consegui atualizar o cartão do pedido %s", pedido.id)

    async def _apagar(self, interaction: discord.Interaction, pedido: LojaPedido) -> None:
        canal = interaction.guild.get_channel(pedido.channel_id)
        if pedido.status == ABERTO or canal is None:
            await _dizer(interaction, "Encerre o pedido antes de apagar o canal.")
            return
        await _dizer(interaction, "Apagando o canal.")
        try:
            await canal.delete(reason=f"Pedido #{pedido.id} apagado por {interaction.user.id}")
        except discord.HTTPException:
            log.exception("Não consegui apagar o canal do pedido %s", pedido.id)

    async def avaliar(self, interaction: discord.Interaction, id_: int, nota: int, comentario: str) -> None:
        if not await self.loja.avaliar(id_, nota, comentario):
            await _dizer(interaction, "Essa compra já foi avaliada.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        pedido = await self.loja.pedido(id_)
        # A avaliação de um teste não pode enganar os membros.
        destino = await buscar_canal(interaction.guild, CANAL_VENDAS_ID if pedido.teste else CANAL_AVALIACOES_ID)
        try:
            if destino is not None:
                await destino.send(view=cartao_avaliacao(pedido, nota, comentario), allowed_mentions=SEM_MENCOES)
        except discord.HTTPException:
            log.exception("Não consegui publicar a avaliação do pedido %s", id_)
        await _dizer(interaction, "Obrigada pela avaliação! 💜")

    # Gestão ----------------------------------------------------------------------
    @commands.command(name="painel-cupons", aliases=["painel-gestao"])
    @commands.check(exigir_gestor)
    async def painel_cupons(self, ctx: commands.Context) -> None:
        """Gestão de cupons e produtos. Fica no canal onde o comando foi usado."""
        if self._aberto_a_membros(ctx.channel):
            await responder(
                ctx, "Aqui todo mundo veria os cupons secretos. Use em um canal que só a equipe vê."
            )
            return
        await self._garantir_cupom(ctx.guild)
        async with self._gestao:
            antigo = await self._painel_de_gestao(ctx.guild)
            novo = await ctx.send(view=await self._cartao_gestao(ctx.guild), allowed_mentions=SEM_MENCOES)
            await self.loja.ajustar(ctx.guild.id, "gestao", f"{novo.channel.id}:{novo.id}")
            if antigo is not None:
                try:
                    await antigo.delete()
                except discord.HTTPException:
                    log.info("O painel de gestão anterior já não existia.")

    async def _cartao_gestao(self, servidor: discord.Guild) -> discord.ui.LayoutView:
        cupons = [(cupom, await self.loja.usos(cupom)) for cupom in await self.loja.cupons(servidor.id)]
        return cartao_gestao(cupons, await self.loja.produtos(servidor.id))

    async def _painel_de_gestao(self, servidor: discord.Guild) -> discord.PartialMessage | None:
        canal_id, _, mensagem_id = (await self.loja.ajuste(servidor.id, "gestao")).partition(":")
        canal = servidor.get_channel_or_thread(int(canal_id)) if canal_id else None
        return canal.get_partial_message(int(mensagem_id)) if canal is not None else None

    async def _atualizar_gestao(self, servidor: discord.Guild) -> None:
        async with self._gestao:
            painel = await self._painel_de_gestao(servidor)
            if painel is None:
                return
            try:
                await painel.edit(view=await self._cartao_gestao(servidor), allowed_mentions=SEM_MENCOES)
            except discord.HTTPException:
                log.info("O painel de gestão não existe mais. Use !painel-cupons para criar outro.")

    async def _atualizar_vitrine(self, servidor: discord.Guild) -> None:
        """O botão Produtos só aparece com algo na lista. Não publica a vitrine se ela ainda não existe."""
        canal = servidor.get_channel(CANAL_LOJA_ID)
        if canal is not None and await self.database.get_panel_message_id(canal.id) is not None:
            await self._publicar_vitrine(canal)

    async def _gerir(self, interaction: discord.Interaction, acao: str) -> None:
        servidor = interaction.guild
        if acao == "novocupom":
            await interaction.response.send_modal(FormularioCupom(self))
            return
        if acao == "novoproduto":
            await interaction.response.send_modal(FormularioProduto(self))
            return
        if acao == "tiraproduto":
            opcoes = [discord.SelectOption(label=p.nome, value=str(p.id)) for p in await self.loja.produtos(servidor.id)]
            aviso = "Sai da lista na hora. Os pedidos abertos continuam."
        else:
            opcoes = [
                discord.SelectOption(label=c.codigo, value=c.codigo, description=f"{c.desconto}% de desconto")
                for c in await self.loja.cupons(servidor.id)
            ]
            aviso = (
                "Para de valer na hora. Quem já usou em um pedido aberto mantém."
                if acao == "tiracupom"
                else "Vou anunciar no canal de promoções, para todos."
            )
        if not opcoes:
            await _dizer(interaction, "Não há nada na lista.")
            await self._atualizar_gestao(servidor)
            return
        await interaction.response.send_modal(FormularioEscolher(self, acao, aviso, opcoes[:25]))

    async def salvar_cupom(
        self, interaction: discord.Interaction, codigo: str, desconto: str, limite: str, dias: str, publico: bool
    ) -> None:
        if not e_gestor(interaction.user):
            await _dizer(interaction, "Você não pode mais mexer nos cupons.")
            return
        codigo, desconto, limite, dias = codigo.strip().upper(), desconto.strip().rstrip("% "), limite.strip(), dias.strip()
        if not CODIGO.fullmatch(codigo):
            await _dizer(interaction, "O código precisa ter de 3 a 20 letras sem acento, números, `-` ou `_`. Exemplo: `VERAO10`.")
            return
        if not _inteiro(desconto, 1, 100):
            await _dizer(interaction, "O desconto precisa ser um número inteiro de **1** a **100**.")
            return
        if (limite and not _inteiro(limite, 1, 99_999)) or (dias and not _inteiro(dias, 1, 365)):
            await _dizer(interaction, "O limite de usos e a validade precisam ser números. A validade vai até **365** dias.")
            return
        servidor = interaction.guild
        atuais = {cupom.codigo for cupom in await self.loja.cupons(servidor.id)}
        if codigo not in atuais and len(atuais) >= MAX_CUPONS:
            await _dizer(interaction, f"Já são {MAX_CUPONS} cupons ativos. Remova algum antes.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        vence_em = int(time.time()) + int(dias) * DIA if dias else None
        novo = await self.loja.salvar_cupom(
            servidor.id, codigo, int(desconto), int(limite or 0), vence_em, publico, interaction.user.id
        )
        feito = "criou" if novo else "atualizou"
        await self._anotar(servidor, f"🎟️ {interaction.user.mention} {feito} o cupom `{codigo}`, de **{int(desconto)}%**.")
        await self._atualizar_gestao(servidor)
        detalhes = [f"limite de {int(limite)} uso(s)" if limite else "sem limite de usos", f"até <t:{vence_em}:d>" if vence_em else "sem vencimento"]
        if not publico:
            detalhes.append("secreto")
        await _dizer(
            interaction, f"Cupom `{codigo}` {'criado' if novo else 'atualizado'}: **{int(desconto)}%**, {', '.join(detalhes)}."
        )

    async def salvar_produto(self, interaction: discord.Interaction, nome: str, preco: str, descricao: str) -> None:
        if not e_gestor(interaction.user):
            await _dizer(interaction, "Você não pode mais mexer nos produtos.")
            return
        nome, valor = " ".join(nome.split()), ler_reais(preco) if preco.strip() else None
        if preco.strip() and valor is None:
            await _dizer(interaction, "Não entendi esse preço. Escreva como `25` ou `25,90`.")
            return
        servidor = interaction.guild
        atuais = {produto.nome.casefold() for produto in await self.loja.produtos(servidor.id)}
        if len(nome) < 2 or (nome.casefold() not in atuais and len(atuais) >= MAX_PRODUTOS):
            await _dizer(interaction, "Escreva o nome do produto." if len(nome) < 2 else f"Já são {MAX_PRODUTOS} produtos. Remova algum antes.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        novo = await self.loja.salvar_produto(servidor.id, nome, valor, descricao)
        visivel = texto_seguro(nome, 80)
        preco_visivel = reais(valor) if valor is not None else "valor a combinar"
        await self._anotar(servidor, f"📦 {interaction.user.mention} {'adicionou' if novo else 'atualizou'} **{visivel}**: {preco_visivel}.")
        await self._atualizar_gestao(servidor)
        await self._atualizar_vitrine(servidor)
        await _dizer(interaction, f"**{visivel}** {'adicionado' if novo else 'atualizado'}: {preco_visivel}.")

    async def escolheu(self, interaction: discord.Interaction, acao: str, valor: str) -> None:
        if not e_gestor(interaction.user):
            await _dizer(interaction, "Você não pode mais mexer na loja.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        servidor = interaction.guild
        if acao == "divulgar":
            await _dizer(interaction, await self._divulgar(servidor, valor))
            return
        if acao == "tiracupom":
            async with self._trava:
                removeu, nome = await self.loja.remover_cupom(servidor.id, valor), f"o cupom `{valor}`"
        else:
            produto = await self.loja.produto(servidor.id, int(valor))
            removeu = produto is not None and await self.loja.remover_produto(servidor.id, produto.id)
            nome = f"**{texto_seguro(produto.nome, 80)}**" if produto else ""
        if removeu:
            await self._anotar(servidor, f"🗑️ {interaction.user.mention} removeu {nome}.")
        await self._atualizar_gestao(servidor)
        if acao == "tiraproduto":
            await self._atualizar_vitrine(servidor)
        await _dizer(interaction, f"Removi {nome}." if removeu else "Isso já tinha sido removido.")

    async def _divulgar(self, servidor: discord.Guild, codigo: str) -> str:
        cupom, destino = await self.loja.cupom(servidor.id, codigo), await buscar_canal(servidor, CANAL_PROMOCOES_ID)
        if cupom is None or destino is None:
            return "Esse cupom não existe mais." if cupom is None else f"Não consegui abrir <#{CANAL_PROMOCOES_ID}>."
        if cupom.vence_em and cupom.vence_em <= time.time():
            return "Esse cupom já venceu. Adicione de novo com uma validade nova antes de divulgar."
        regras = ["Uma vez por pessoa"]
        if cupom.limite:
            regras.append(f"só {cupom.limite} uso(s) no total")
        if cupom.vence_em:
            regras.append(f"até <t:{cupom.vence_em}:f>")
        try:
            await destino.send(
                view=cartao(
                    f"🎟️ {cupom.desconto}% de desconto na Storeclub",
                    f"Use o código **`{cupom.codigo}`** ao comprar em <#{CANAL_LOJA_ID}>.", f"-# {', '.join(regras)}.",
                ),
                allowed_mentions=SEM_MENCOES,
            )
        except discord.HTTPException:
            return f"Não consegui escrever em <#{CANAL_PROMOCOES_ID}>. Preciso de **Ver canal** e **Enviar mensagens**."
        return f"Cupom `{codigo}` divulgado em <#{CANAL_PROMOCOES_ID}>."

    async def _anotar(self, servidor: discord.Guild, texto: str) -> None:
        """Quem mexeu no quê. Não sai em canal aberto, para não revelar um cupom secreto."""
        canal = await buscar_canal(servidor, CANAL_VENDAS_ID)
        if canal is None or self._aberto_a_membros(canal):
            return
        try:
            await canal.send(view=criar_aviso(texto), allowed_mentions=SEM_MENCOES)
        except discord.HTTPException:
            log.warning("Não consegui anotar a mudança em %s", CANAL_VENDAS_ID)

    @commands.command(name="vendas")
    @commands.check(exigir_gestor)
    async def vendas(self, ctx: commands.Context, dias: commands.Range[int, 1, 365] = 30) -> None:
        """Vendas, valores, vendedores e cupons do período. Testes não contam."""
        if self._aberto_a_membros(ctx.channel):
            await responder(ctx, "Aqui todo mundo veria os valores. Use em um canal que só a equipe vê.")
            return
        blocos = texto_resumo(await self.loja.resumo(ctx.guild.id, dias))
        await ctx.send(view=cartao(f"💰 Vendas dos últimos {dias} dias", *blocos), allowed_mentions=SEM_MENCOES)

    # Testes ----------------------------------------------------------------------
    @commands.command(name="teste-loja")
    @commands.check(exigir_gestor)
    async def teste_loja(self, ctx: commands.Context) -> None:
        """Confere canais, permissões, cargos e banner, sem publicar nada."""
        itens = self._conferir(ctx.guild)
        faltam = sum(not certo for certo, _ in itens)
        linhas = [f"{'✅' if certo else '❌'} {texto}" for certo, texto in itens]
        await responder(ctx, "\n".join(linhas), titulo=f"🧪 {faltam} ponto(s) para acertar" if faltam else "🧪 Tudo certo com a loja")

    @commands.command(name="teste-cupom")
    @commands.check(exigir_gestor)
    async def teste_cupom(self, ctx: commands.Context, codigo: str) -> None:
        """Diz se o cupom funcionaria para você, sem gastar."""
        codigo = codigo.strip().upper()[:32]
        cupom = await self.loja.cupom(ctx.guild.id, codigo)
        visivel = discord.utils.escape_markdown(codigo)
        if problema := await self.loja.problema_do_cupom(ctx.guild.id, ctx.author.id, codigo):
            await responder(ctx, f"❌ **{visivel}** não funcionaria para você: {problema}.")
            return
        await responder(
            ctx,
            f"✅ **{visivel}** funciona: **{cupom.desconto}%** de desconto.\n"
            f"Uma compra de {reais(100_00)} sairia por **{reais(com_desconto(100_00, cupom.desconto))}**.",
        )

    @commands.command(name="teste-venda")
    @commands.check(exigir_gestor)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def teste_venda(self, ctx: commands.Context) -> None:
        """Manda um registro de exemplo ao canal de vendas. Não entra na soma."""
        agora = int(time.time())
        exemplo = LojaPedido(
            id=0, guild_id=ctx.guild.id, user_id=ctx.author.id, channel_id=0, produto="Cargo personalizado", detalhes="",
            preco=20_00, cupom="", desconto=0, valor=20_00, vendedor_id=ctx.author.id, status=CONCLUIDO, teste=True,
            criado_em=agora, encerrado_em=agora,
        )
        destino = await buscar_canal(ctx.guild, CANAL_VENDAS_ID)
        try:
            if destino is None:
                raise commands.ChannelNotFound(str(CANAL_VENDAS_ID))
            await destino.send(view=cartao_registro(exemplo), allowed_mentions=SEM_MENCOES)
        except (discord.HTTPException, commands.ChannelNotFound):
            await responder(ctx, f"❌ Não consegui escrever em <#{CANAL_VENDAS_ID}>. Preciso de **Ver canal** e **Enviar mensagens**.")
            return
        await responder(ctx, f"✅ Registro de teste enviado em <#{CANAL_VENDAS_ID}>.")

    @commands.command(name="teste-pedido")
    @commands.check(exigir_gestor)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def teste_pedido(self, ctx: commands.Context, cupom: str = "") -> None:
        """Abre um pedido de verdade em seu nome. Não chama a equipe, não soma nas vendas e devolve o cupom."""
        resposta = await self.abrir(ctx.author, "Cargo personalizado", "Pedido de teste.", 20_00, cupom, teste=True)
        await responder(
            ctx,
            f"{resposta}\n-# Lá, toque em Assumir, Confirmar compra e Avaliar para ver o caminho todo. A equipe não é chamada, "
            "a venda não soma e o cupom volta a ficar livre no fim.",
        )

    # Acompanhamento --------------------------------------------------------------
    @tasks.loop(minutes=15)
    async def rotina(self) -> None:
        for pedido in await self.loja.abertos():
            try:
                await self._acompanhar(pedido)
            except Exception:
                log.exception("Falha ao acompanhar o pedido %s", pedido.id)

    @rotina.before_loop
    async def _aguardar(self) -> None:
        await self.bot.wait_until_ready()

    async def _acompanhar(self, pedido: LojaPedido) -> None:
        servidor, idade = self.bot.get_guild(pedido.guild_id), time.time() - pedido.criado_em
        if servidor is None or servidor.unavailable or idade < 300:
            return
        canal = servidor.get_channel(pedido.channel_id)
        if canal is None:
            await self.encerrar(pedido, CANCELADO, "")
        elif idade >= COBRAR_EQUIPE and pedido.vendedor_id is None and not pedido.lembrado and not pedido.teste:
            await self.loja.atualizar(pedido.id, lembrado=True)
            cargos = [discord.Object(CARGO_VENDEDOR_ID), discord.Object(CARGO_CHEFE_VENDAS_ID)]
            await canal.send(
                view=criar_aviso(f"<@&{CARGO_VENDEDOR_ID}> <@&{CARGO_CHEFE_VENDAS_ID}>, este pedido ainda espera alguém assumir."),
                allowed_mentions=discord.AllowedMentions(everyone=False, users=False, roles=cargos),
            )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, canal: discord.abc.GuildChannel) -> None:
        if canal.id in self.pedidos and (pedido := await self.loja.do_canal(canal.id)):
            await self.encerrar(pedido, CANCELADO, "")

    @commands.Cog.listener()
    async def on_member_remove(self, membro: discord.Member) -> None:
        for pedido in await self.loja.abertos(membro.guild.id, membro.id):
            await self.encerrar(pedido, CANCELADO, "A pessoa saiu do servidor.")


def _inteiro(texto: str, minimo: int, maximo: int) -> bool:
    return texto.isascii() and texto.isdigit() and minimo <= int(texto) <= maximo


def _permissoes(
    servidor: discord.Guild, cliente: discord.Member
) -> dict[discord.Role | discord.Member, discord.PermissionOverwrite]:
    # O Discord recusa a criação se eu tentar dar uma permissão que não tenho.
    minhas = servidor.me.guild_permissions
    conversar = ("view_channel", "send_messages", "read_message_history", "attach_files", "embed_links")
    falar = {nome: True for nome in conversar if getattr(minhas, nome)}
    gestao = {nome: True for nome in ("manage_channels", "manage_messages", "external_emojis") if getattr(minhas, nome)}
    permissoes: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {
        servidor.default_role: discord.PermissionOverwrite(view_channel=False),
        cliente: discord.PermissionOverwrite(**falar),
        servidor.me: discord.PermissionOverwrite(**falar, **gestao),
    }
    for cargo_id in (CARGO_VENDEDOR_ID, CARGO_CHEFE_VENDAS_ID):
        if cargo := servidor.get_role(cargo_id):
            permissoes[cargo] = discord.PermissionOverwrite(**falar)
    for chefe_id in CHEFES:
        if chefe := servidor.get_member(chefe_id):
            permissoes[chefe] = discord.PermissionOverwrite(**falar)
    return permissoes


async def _dizer(interaction: discord.Interaction, texto: str) -> None:
    """Resposta que só quem clicou vê."""
    enviar = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await enviar(view=criar_aviso(texto), ephemeral=True, allowed_mentions=SEM_MENCOES)
