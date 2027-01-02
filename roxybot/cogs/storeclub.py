"""Storeclub: vitrine, pedidos privados, Pix automático e entrega."""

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
    CANAL_COMPROVANTES_ID,
    CANAL_GERENCIA_ID,
    CANAL_LOJA_ID,
    CANAL_VENDAS_ID,
    CATEGORIA_LOJA_ID,
    CHEFES,
)
from ..loja.banco import ABERTO, ANDAMENTO, CANCELADO, CONCLUIDO, DEVOLVIDO, PAGO, VENDIDO, Loja
from ..loja.caixa import SUSPEITO as PAGAMENTO_SUSPEITO
from ..loja.caixa import VIVAS, Achado, Caixa
from ..loja.cartoes import (
    OUTRO,
    BotaoLoja,
    FormularioAvaliar,
    FormularioCompra,
    FormularioUsarCupom,
    FormularioValor,
    cartao,
    cartao_avaliacao,
    cartao_comprovante,
    cartao_consulta,
    cartao_encerrado,
    cartao_pago,
    cartao_pedido,
    cartao_pix,
    cartao_pix_parado,
    cartao_registro,
    lista_de_cupons,
    lista_de_produtos,
)
from ..loja.dinheiro import com_desconto, ler_reais, reais
from ..loja.efi import EfiErro
from ..loja.equipe import (
    CARGO_CHEFE_VENDAS_ID,
    CARGO_VENDEDOR_ID,
    aberto_a_membros,
    e_gestor,
    e_vendedor,
    exigir_gestor,
    exigir_painel,
    percentual_de,
    vantagem_de,
)
from ..loja.qrcode import qrcode
from ..loja.termos import TITULO as TERMOS_TITULO
from ..loja.termos import texto_dos_termos, versao_de
from ..models import LojaPagamento, LojaPedido
from ..textos import Campo, Editavel, Mensagem
from ..utils.componentes import criar_aviso, criar_painel, dizer, responder
from ..utils.envio import PASTA_BANNERS, buscar_canal
from ..utils.membros import simplificar
from ..utils.paineis_booster import publicar_painel
from ..utils.transcricao import transcrever

log = logging.getLogger(__name__)

# ─── TEXTOS PARA EDITAR ──────────────────────────────────────────────────
# Dá para mudar por aqui ou no Discord, com !editar. O que for salvo por lá tem prioridade.
# Os termos ficam em loja/termos.py.
BANNER_STORECLUB = PASTA_BANNERS / "storeclub.png"

PAINEL_TITULO = """\
## <a:emoji_1432:1588288343521763451> STORECLUB
-# Sua próxima descoberta começa aqui."""

PAINEL_APRESENTACAO = """\
<a:lucidanimed:1588288345748938935> Explore a vitrine do **Connect Club** e encontre algo com a sua cara."""

PAINEL_COMO = """\
**Como comprar**
<a:lucidanimed:1588288345748938935> Toque em **Comprar** para enviar um pedido privado à equipe.
<a:lucidanimed:1588288345748938935> Toque em **Cupom** para consultar os descontos ativos."""

PAINEL_NOTA = "-# Cada cupom pode ser usado uma vez por pessoa."

BOTAO_COMPRAR_TEXTO = "Comprar"
BOTAO_COMPRAR_EMOJI = "<:bolsadedinheiro:1588743597161709621>"
BOTAO_CUPOM_TEXTO = "Cupom"
BOTAO_CUPOM_EMOJI = "<:pureza_g:1588743598742966393>"
FORMULARIO_TITULO = "Pedido de compra"
# ─── FIM DOS TEXTOS ──────────────────────────────────────────────────────

TEXTOS = Mensagem(
    chave="storeclub",
    nome="Storeclub",
    icone="🛍️",
    descricao="A vitrine da loja",
    campos={
        "titulo": Campo("Título", PAINEL_TITULO, obrigatorio=True, maximo=500),
        "apresentacao": Campo("Apresentação", PAINEL_APRESENTACAO),
        "como": Campo("Como comprar", PAINEL_COMO),
        "extra": Campo("Bloco extra", "", "Opcional. Bom para avisar uma promoção."),
        "nota": Campo("Nota do rodapé", PAINEL_NOTA, maximo=500),
    },
)

# Pedido que ninguém assumiu, ou que foi pago e não entregue, depois deste tempo: a equipe é chamada mais uma vez.
COBRAR_EQUIPE = 6 * 3600
# Contra quem abre e cancela pedidos só para incomodar a equipe.
PEDIDOS_POR_HORA = 3
# Contra erro de digitação: R$ 1.000,00 por pedido.
MAXIMO_POR_PEDIDO = 1_000_00

# De quanto em quanto tempo perguntar ao banco: rápido no começo, mais calmo depois de 10 minutos.
INTERVALO, INTERVALO_LONGO, APRESSADO = 5, 15, 600
CONFERIR_DEVOLUCOES = 6 * 3600
# Falhas seguidas do banco até avisar a gerência.
FALHAS_PARA_AVISAR = 12

# Código Pix colado por alguém, e coisas que parecem uma chave.
CODIGO_PIX = re.compile(r"br\.gov\.bcb\.pix", re.IGNORECASE)
PARECE_CHAVE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[\w.+-]+@[\w-]+\.[\w.]+"
    r"|(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)|\(?\d{2}\)?\s?9\d{4}[\s-]?\d{4}(?!\d)",
    re.IGNORECASE,
)
SEM_MENCOES = discord.AllowedMentions.none()


def painel_da_loja(
    imagem_url: str | None, *, com_produtos: bool = False, emojis: bool = True, textos: dict[str, str] | None = None
) -> discord.ui.LayoutView:
    """Mesmo desenho dos painéis de booster e parcerias."""
    botoes = [
        BotaoLoja("comprar", rotulo=BOTAO_COMPRAR_TEXTO, icone=BOTAO_COMPRAR_EMOJI if emojis else ""),
        BotaoLoja("cupom", rotulo=BOTAO_CUPOM_TEXTO, icone=BOTAO_CUPOM_EMOJI if emojis else ""),
    ]
    if com_produtos:
        botoes.append(BotaoLoja("produtos"))
    botoes.append(BotaoLoja("termos"))
    return criar_painel(
        *(textos or TEXTOS.originais).values(), imagem_url=imagem_url, descricao="Roxy apresenta a vitrine Storeclub", botoes=botoes
    )


class Storeclub(commands.Cog):
    """Vitrine pública, pedidos em canais privados e o caminho do dinheiro."""

    def __init__(self, bot: commands.Bot, database: Database, caixa: Caixa, responsavel: str = "") -> None:
        self.bot = bot
        self.database = database
        self.caixa = caixa
        self.loja = Loja(database)
        self.termos = texto_dos_termos(responsavel)
        # Canais com pedido em andamento, para não consultar o banco a cada mensagem do servidor.
        self.pedidos: set[int] = set()
        # Um pedido ou cupom por vez: impede dois cliques de passarem do limite juntos.
        self.trava = asyncio.Lock()
        self._vitrine = asyncio.Lock()
        # Uma coisa por vez em cada pedido: gerar, cancelar e receber nunca se cruzam.
        self._dinheiro: dict[int, asyncio.Lock] = {}
        self._proxima: dict[int, float] = {}
        self._falhas = 0
        self._ver_devolucoes = 0.0

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(BotaoLoja)
        self.pedidos = {pedido.channel_id for pedido in await self.loja.em_andamento()}
        self.rotina.start()
        if self.caixa.efi is not None:
            self.conferir_pix.start()

    async def cog_unload(self) -> None:
        self.rotina.cancel()
        self.conferir_pix.cancel()
        self.bot.remove_dynamic_items(BotaoLoja)
        if self.caixa.efi is not None:
            await self.caixa.efi.fechar()

    def e_pedido(self, canal_id: int) -> bool:
        return canal_id in self.pedidos

    def _so_um(self, pedido_id: int) -> asyncio.Lock:
        return self._dinheiro.setdefault(pedido_id, asyncio.Lock())

    # Vitrine ---------------------------------------------------------------------
    def editaveis(self) -> tuple[Editavel, ...]:
        return (Editavel(TEXTOS, lambda pessoa, textos: painel_da_loja(None, textos=textos), self._republicar),)

    async def _republicar(self, servidor: discord.Guild) -> str:
        if await self.database.get_panel_message_id(CANAL_LOJA_ID) is None:
            return "Use `!painel-storeclub` para publicar."
        canal = await buscar_canal(servidor, CANAL_LOJA_ID)
        if canal is not None and await self.publicar_vitrine(canal):
            return f"A vitrine em <#{CANAL_LOJA_ID}> já foi atualizada."
        return f"Não consegui atualizar <#{CANAL_LOJA_ID}>. Use `!teste-loja` para ver o que falta."

    async def publicar_vitrine(self, canal: discord.TextChannel | discord.Thread) -> bool:
        com_produtos, textos = bool(await self.loja.produtos(canal.guild.id)), self.database.textos.de(canal.guild.id, TEXTOS)
        async with self._vitrine:
            # O Discord recusa a mensagem inteira se um emoji de botão foi apagado: aí vão os comuns.
            for emojis in (True, False):
                layout = partial(painel_da_loja, com_produtos=com_produtos, emojis=emojis, textos=textos)
                if await publicar_painel(canal, self.database, layout, atualizar=True, banner=BANNER_STORECLUB):
                    return True
        return False

    @commands.command(name="painel-storeclub")
    @commands.check(exigir_painel)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def painel_storeclub(self, ctx: commands.Context) -> None:
        """Envia a vitrine ao canal da loja ou atualiza a que já está lá."""
        canal = await buscar_canal(ctx.guild, CANAL_LOJA_ID)
        if canal is None or not await self.publicar_vitrine(canal):
            await responder(
                ctx,
                f"Não consegui publicar em <#{CANAL_LOJA_ID}>. Preciso de **Ver canal**, **Enviar mensagens**, "
                "**Anexar arquivos** e **Ver histórico**.",
            )
            return
        await self.bot.get_cog("StoreclubGestao").garantir_cupom(ctx.guild)
        problemas = [texto for bom, texto in await self.bot.get_cog("StoreclubTestes").conferir(ctx.guild) if not bom]
        await responder(
            ctx, f"Painel da Storeclub publicado em <#{CANAL_LOJA_ID}>." + "".join(f"\n⚠️ {texto}" for texto in problemas)
        )

    # Botões ----------------------------------------------------------------------
    async def apertou(self, interaction: discord.Interaction, acao: str, id_: int) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        servidor = interaction.guild
        if acao == "comprar":
            await self._abrir_formulario(interaction)
        elif acao == "cupom":
            cupons = lista_de_cupons(await self.loja.cupons(servidor.id, so_publicos=True))
            texto = f"{cupons}\n\nInforme o código no pedido. Ele fica reservado durante o atendimento e só é gasto com o pagamento."
            await self._mostrar(interaction, "🎟️ Cupons da Storeclub", texto if cupons else "Nenhum cupom ativo agora. Fique de olho nas promoções!")
        elif acao == "produtos":
            lista = lista_de_produtos(await self.loja.produtos(servidor.id))
            await self._mostrar(interaction, "📦 Produtos", lista or "Ainda não há produtos na lista. Toque em **Comprar** e conte o que procura.")
        elif acao == "termos":
            await self._mostrar(interaction, TERMOS_TITULO, self.termos)
        elif acao in ("novocupom", "tiracupom", "divulgar", "novoproduto", "tiraproduto"):
            await self.bot.get_cog("StoreclubGestao").apertou(interaction, acao)
        else:
            await self._no_pedido(interaction, acao, id_)

    async def _mostrar(self, interaction: discord.Interaction, titulo: str, texto: str) -> None:
        await interaction.response.send_message(view=cartao(titulo, texto), ephemeral=True, allowed_mentions=SEM_MENCOES)

    async def _no_pedido(self, interaction: discord.Interaction, acao: str, id_: int) -> None:
        pedido, pessoa = await self.loja.pedido(id_), interaction.user
        if pedido is None or pedido.guild_id != interaction.guild.id:
            await dizer(interaction, "Não encontrei esse pedido.")
            return
        cliente, equipe = pedido.user_id == pessoa.id, e_vendedor(pessoa)
        if not equipe and not (cliente and acao in ("cancelar", "aplicar", "avaliar", "copiar", "renovar")):
            await dizer(interaction, "Esse botão é da equipe de vendas.")
        elif acao == "avaliar":
            if not cliente:
                await dizer(interaction, "Só quem comprou pode avaliar.")
            elif pedido.status != CONCLUIDO or pedido.nota:
                await dizer(interaction, "Essa compra já foi avaliada." if pedido.nota else "Dá para avaliar depois da entrega.")
            else:
                await interaction.response.send_modal(FormularioAvaliar(self, id_))
        elif acao == "apagar":
            await self._apagar(interaction, pedido)
        elif acao == "entregar":
            await self._entregar(interaction, pedido)
        elif pedido.status != ABERTO:
            await dizer(interaction, "Esse pedido já foi pago." if pedido.status == PAGO else "Esse pedido já foi encerrado.")
        else:
            await self._em_aberto(interaction, acao, pedido, await self.caixa.atual(id_))

    async def _em_aberto(
        self, interaction: discord.Interaction, acao: str, pedido: LojaPedido, pagamento: LojaPagamento | None
    ) -> None:
        pessoa, cliente = interaction.user, pedido.user_id == interaction.user.id
        if acao == "aplicar":
            if pagamento is not None:
                await dizer(interaction, "O Pix já foi gerado com o valor combinado. Peça à equipe para conferir.")
                return
            await interaction.response.send_modal(FormularioUsarCupom(self, pedido.id))
        elif acao == "copiar":
            if pagamento is None or pagamento.estado not in VIVAS or pagamento.vence_em <= time.time():
                await dizer(interaction, "Esse Pix não vale mais. Gere ou peça um novo.")
                return
            # Só o código, para copiar a mensagem inteira no celular.
            texto = discord.ui.LayoutView(timeout=None).add_item(discord.ui.TextDisplay(pagamento.codigo))
            await interaction.response.send_message(view=texto, ephemeral=True, allowed_mentions=SEM_MENCOES)
        elif acao == "renovar":
            if pagamento is None or (pagamento.estado in VIVAS and pagamento.vence_em > time.time()):
                await dizer(interaction, "O Pix atual ainda vale. Ele está aqui no canal.")
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            await dizer(interaction, await self._cobrar(interaction.guild, pedido.id, pagamento.valor, pagamento.gerado_por))
        elif acao == "cancelar":
            await interaction.response.defer(ephemeral=True, thinking=True)
            await dizer(interaction, await self.cancelar(pedido, f"Cancelado por {pessoa.mention}."))
        elif cliente and not pedido.teste and pessoa.id not in CHEFES:
            await dizer(interaction, "Você não pode atender a própria compra.")
        elif acao == "assumir":
            await self._assumir(interaction, pedido)
        elif motivo := self.caixa.impedimento(teste=pedido.teste):
            await dizer(interaction, motivo)
        else:
            await interaction.response.send_modal(FormularioValor(self, pedido, pagamento))

    # Abrir pedido ----------------------------------------------------------------
    async def _impedimento(self, servidor: discord.Guild, pessoa: discord.Member) -> str:
        for pedido in await self.loja.em_andamento(servidor.id, pessoa.id):
            if servidor.get_channel(pedido.channel_id) is not None:
                return f"Você já tem um pedido em andamento: <#{pedido.channel_id}>"
        if not e_vendedor(pessoa) and await self.loja.recentes(servidor.id, pessoa.id, int(time.time()) - 3600) >= PEDIDOS_POR_HORA:
            return "Você abriu vários pedidos agora há pouco. Espere um pouquinho e tente de novo."
        return ""

    async def _abrir_formulario(self, interaction: discord.Interaction) -> None:
        if motivo := await self._impedimento(interaction.guild, interaction.user):
            await dizer(interaction, motivo)
            return
        produtos = await self.loja.produtos(interaction.guild.id)
        await interaction.response.send_modal(FormularioCompra(self, FORMULARIO_TITULO, produtos))

    async def criar_pedido(
        self, interaction: discord.Interaction, *, escolha: str, detalhes: str, cupom: str, aceitou: bool
    ) -> None:
        if not aceitou:
            await dizer(interaction, "Para comprar, leia os **Termos** no painel e marque as duas opções do formulário.")
            return
        nome, preco = detalhes, None
        if escolha != OUTRO:
            produto = await self.loja.produto(interaction.guild.id, int(escolha))
            if produto is None:
                await dizer(interaction, "Esse produto acabou de sair da lista. Escolha outro, por favor.")
                return
            nome, preco = produto.nome, produto.preco
        elif len(detalhes) < 3:
            await dizer(interaction, "Você escolheu **Outro pedido**: conte no campo **Detalhes** o que quer comprar.")
            return
        else:
            # Sem produto da lista, o começo do texto é o nome. O resto continua nos detalhes.
            nome, detalhes = detalhes[:120], detalhes if len(detalhes) > 120 else ""
        await interaction.response.defer(ephemeral=True, thinking=True)
        await dizer(interaction, await self.abrir(interaction.user, nome, detalhes, preco, cupom, aceitou_termos=True))

    async def abrir(
        self, cliente: discord.Member, produto: str, detalhes: str, preco: int | None, cupom: str, *,
        aceitou_termos: bool = False, teste: bool = False,
    ) -> str:
        """Cria o canal privado, reserva o cupom e chama a equipe. Devolve a resposta para quem pediu."""
        servidor = cliente.guild
        async with self.trava:
            if motivo := await self._impedimento(servidor, cliente):
                return motivo
            pedido = await self.loja.abrir(servidor.id, cliente.id, 0, produto, detalhes, preco, teste=teste)
            if aceitou_termos:
                await self.loja.aceitar_termos(servidor.id, pedido.id, versao_de(self.termos), self.termos)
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
                        pedido, aviso=aviso, vantagem=vantagem_de(cliente), chamar=not teste, aceite=await self.loja.aceite(pedido.id),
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
        await self.loja.mudar(await self.loja.pedido(id_), ABERTO, CANCELADO)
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
        return f"🎟️ Cupom `{codigo}` reservado: **{cupom.desconto}% de desconto**. Ele só é gasto com o pagamento."

    async def aplicar_cupom(self, interaction: discord.Interaction, id_: int, codigo: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.trava:
            pedido = await self.loja.pedido(id_)
            if pedido.status != ABERTO or pedido.cupom or await self.caixa.atual(id_) is not None:
                aberto = pedido.status == ABERTO
                await dizer(interaction, "Esse pedido já tem um cupom ou um Pix gerado." if aberto else "Esse pedido já foi encerrado.")
                return
            aviso = await self._reservar(pedido, pedido.channel_id, codigo)
        await self._atualizar_cartao(interaction.guild, id_)
        await dizer(interaction, aviso or "Escreva o código do cupom.")

    # Atender ---------------------------------------------------------------------
    async def _assumir(self, interaction: discord.Interaction, pedido: LojaPedido) -> None:
        if pedido.vendedor_id is not None:
            await dizer(interaction, f"Esse pedido já está com <@{pedido.vendedor_id}>.")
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
        await dizer(interaction, "É com você. Com o valor combinado, toque em **Gerar Pix**.")

    async def _entregar(self, interaction: discord.Interaction, pedido: LojaPedido) -> None:
        pessoa = interaction.user
        if pedido.user_id == pessoa.id and not pedido.teste and pessoa.id not in CHEFES:
            await dizer(interaction, "Você não pode entregar a própria compra.")
            return
        if pedido.status != PAGO:
            espera = "Só dá para entregar depois que o banco confirmar o pagamento."
            await dizer(interaction, espera if pedido.status == ABERTO else "Esse pedido já foi encerrado.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        fechou = await self._encerrar(pedido, CONCLUIDO, f"Entregue por {pessoa.mention}.")
        await dizer(interaction, "Entrega registrada." if fechou else "Esse pedido já foi encerrado.")

    # Pix -------------------------------------------------------------------------
    async def gerar_pix(self, interaction: discord.Interaction, id_: int, texto: str) -> None:
        valor, pessoa = ler_reais(texto), interaction.user
        pedido = await self.loja.pedido(id_)
        if not e_vendedor(pessoa):
            await dizer(interaction, "Esse botão é da equipe de vendas.")
            return
        if valor is None:
            await dizer(interaction, "Não entendi esse valor. Escreva como `25` ou `25,90`.")
            return
        if valor > MAXIMO_POR_PEDIDO:
            await dizer(interaction, f"O limite por pedido é **{reais(MAXIMO_POR_PEDIDO)}**. Confira se não sobrou um zero.")
            return
        if not e_gestor(pessoa) and valor < (minimo := self._minimo(interaction.guild, pedido)):
            await dizer(
                interaction, f"Com o cupom e a vantagem do cliente, o mínimo é **{reais(minimo)}**. Menos que isso, só <@&{CARGO_CHEFE_VENDAS_ID}>."
            )
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        if valor == 0:
            await dizer(interaction, await self._liberar_de_graca(interaction.guild, id_, pessoa))
            return
        await dizer(interaction, await self._cobrar(interaction.guild, id_, valor, pessoa.id))

    def _minimo(self, servidor: discord.Guild, pedido: LojaPedido) -> int:
        """O menor valor que um vendedor pode cobrar sozinho."""
        if pedido.preco is None:
            return 1
        cliente = servidor.get_member(pedido.user_id)
        return com_desconto(com_desconto(pedido.preco, pedido.desconto), percentual_de(cliente))

    async def _liberar_de_graca(self, servidor: discord.Guild, id_: int, pessoa: discord.Member) -> str:
        """Cupom de 100% ou brinde. Só a chefia, e fica registrado quem liberou."""
        if not e_gestor(pessoa):
            return f"Pedido de graça só com <@&{CARGO_CHEFE_VENDAS_ID}>."
        async with self._so_um(id_):
            pedido = await self.loja.pedido(id_)
            if pedido.status != ABERTO:
                return "Esse pedido não está mais aberto."
            if await self._derrubar(pedido):
                return "O Pix deste pedido acabou de ser pago. Nada foi liberado de graça."
            if not await self.loja.mudar(pedido, ABERTO, PAGO, valor=0, vendedor_id=pedido.vendedor_id or pessoa.id, lembrado=False):
                return "Esse pedido não está mais aberto."
            await self._anunciar_venda(servidor, id_, None, f"🎁 Sem cobrança, liberado por {pessoa.mention}.")
        return "Pedido liberado sem cobrança."

    async def _cobrar(self, servidor: discord.Guild, id_: int, valor: int, quem: int) -> str:
        """Cria a cobrança no banco e mostra o QR Code. Devolve a resposta para quem pediu."""
        async with self._so_um(id_):
            pedido = await self.loja.pedido(id_)
            canal = servidor.get_channel(pedido.channel_id)
            if pedido.status != ABERTO or canal is None:
                return "Esse pedido não está mais aberto."
            if motivo := self.caixa.impedimento(teste=pedido.teste):
                return motivo
            anterior = await self.caixa.atual(id_)
            if await self._derrubar(pedido):
                return "O Pix anterior acabou de ser pago. Não gerei outro."
            try:
                pagamento = await self.caixa.cobrar(pedido, valor, quem)
            except EfiErro as erro:
                log.error("Não consegui criar o Pix do pedido %s: %s", id_, erro)
                return "O banco não criou o Pix agora. Espere um minuto e tente de novo. Se continuar, use `!teste-pix`."
            nome = f"pix-{id_}.png"
            try:
                mensagem = await canal.send(
                    view=cartao_pix(pedido, pagamento, f"attachment://{nome}"),
                    file=discord.File(qrcode(pagamento.codigo), filename=nome),
                    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(pedido.user_id)]),
                )
            except discord.HTTPException:
                log.exception("Não consegui enviar o Pix do pedido %s", id_)
                await self._derrubar(pedido)
                return "Não consegui enviar o Pix. Preciso de **Enviar mensagens** e **Anexar arquivos** neste canal."
            await self.caixa.anotar(pagamento.id, mensagem_id=mensagem.id)
            await self._parar_pix(canal, pedido, anterior, "Este Pix foi trocado. Use o mais novo, no fim do canal.")
            if pedido.vendedor_id is None:
                await self.loja.atualizar(id_, vendedor_id=quem)
        await self._atualizar_cartao(servidor, id_)
        return f"Pix de **{reais(valor)}** enviado. Eu aviso aqui no canal quando o dinheiro cair."

    async def _derrubar(self, pedido: LojaPedido) -> bool:
        """Cancela as cobranças do pedido no banco. True se uma delas já tinha sido paga. Só com a trava do pedido."""
        if self.caixa.efi is None:
            return False
        achou = await self.caixa.derrubar(pedido.id)
        if achou is None:
            return False
        await self._tratar(*achou)
        return True

    async def _parar_pix(
        self, canal: discord.TextChannel, pedido: LojaPedido, pagamento: LojaPagamento | None, texto: str, *, renovar: bool = False
    ) -> None:
        if pagamento is None or pagamento.mensagem_id is None:
            return
        try:
            await canal.get_partial_message(pagamento.mensagem_id).edit(
                view=cartao_pix_parado(pedido, texto, renovar=renovar), attachments=[], allowed_mentions=SEM_MENCOES
            )
        except discord.HTTPException:
            log.warning("Não consegui esconder o Pix do pedido %s", pedido.id)

    @tasks.loop(seconds=INTERVALO)
    async def conferir_pix(self) -> None:
        """Pergunta ao banco sobre cada Pix que ainda pode ser pago."""
        try:
            agora = time.time()
            vivas = await self.caixa.vivas()
            self._proxima = {p.id: self._proxima.get(p.id, 0.0) for p in vivas}
            vez = [p for p in vivas if self._proxima[p.id] <= agora]
            for pagamento in vez:
                lento = agora - pagamento.criado_em > APRESSADO
                self._proxima[pagamento.id] = agora + (INTERVALO_LONGO if lento else INTERVALO) - 1
            limite = asyncio.Semaphore(5)
            resultados = await asyncio.gather(*(self._conferir_um(p.id, p.pedido_id, limite) for p in vez))
            await self._contar_falhas(resultados)
        except Exception:
            # Um erro aqui nunca pode parar a conferência.
            log.exception("Falha ao conferir os Pix")

    async def _conferir_um(self, id_: int, pedido_id: int, limite: asyncio.Semaphore) -> bool:
        """False se o banco não respondeu."""
        async with limite, self._so_um(pedido_id):
            try:
                pagamento = await self.caixa.buscar(id_)
                if pagamento.estado in VIVAS:
                    await self._tratar(pagamento, await self.caixa.conferir(pagamento))
            except EfiErro as erro:
                log.warning("O banco não respondeu sobre o pedido %s: %s", pedido_id, erro)
                return False
            except Exception:
                log.exception("Falha ao tratar o Pix do pedido %s", pedido_id)
            return True

    async def _contar_falhas(self, resultados: list[bool]) -> None:
        if not resultados:
            return
        self._falhas = 0 if any(resultados) else self._falhas + 1
        if self._falhas == FALHAS_PARA_AVISAR:
            await self._alertar(
                "O banco não está respondendo. Os Pix continuam guardados e serão confirmados assim que ele voltar. "
                "**Não entreguem por comprovante.**"
            )

    async def _tratar(self, pagamento: LojaPagamento, achado: Achado) -> None:
        if achado is Achado.NADA:
            return
        pedido = await self.loja.pedido(pagamento.pedido_id)
        servidor = self.bot.get_guild(pedido.guild_id)
        if servidor is None:
            return
        if achado is Achado.PAGOU:
            await self._pagou(servidor, pedido, pagamento)
        elif achado is Achado.SUSPEITO:
            await self._alertar(
                f"O banco diz que a cobrança do pedido **#{pedido.id}** foi paga, mas o valor, a chave ou o número do Pix não batem. "
                f"Não confirmei a venda. Confiram no extrato do Efí: `{pagamento.txid}`."
            )
        elif pedido.status == ABERTO and (canal := servidor.get_channel(pedido.channel_id)) is not None:
            await self._parar_pix(canal, pedido, pagamento, "Este Pix venceu e não pode mais ser pago.", renovar=True)

    async def _pagou(self, servidor: discord.Guild, pedido: LojaPedido, pagamento: LojaPagamento) -> None:
        vendedor = pedido.vendedor_id or pagamento.gerado_por
        if await self.loja.mudar(pedido, ABERTO, PAGO, valor=pagamento.valor, vendedor_id=vendedor, lembrado=False):
            await self._anunciar_venda(servidor, pedido.id, pagamento, "✅ **Pago.** O banco confirmou.")
            return
        # O dinheiro entrou, mas o pedido não esperava mais por ele: cancelado antes, ou pago duas vezes.
        await self.caixa.anotar(pagamento.id, estado=PAGAMENTO_SUSPEITO)
        await self._alertar(
            f"Caiu um Pix de **{reais(pagamento.valor)}** de <@{pedido.user_id}> no pedido **#{pedido.id}**, que não esperava mais pagamento. "
            f"Provavelmente precisa devolver, pelo app do Efí.\n-# Cobrança `{pagamento.txid}`"
        )

    async def _anunciar_venda(self, servidor: discord.Guild, id_: int, pagamento: LojaPagamento | None, texto: str) -> None:
        pedido = await self.loja.pedido(id_)
        if pagamento is not None:
            pagamento = await self.caixa.buscar(pagamento.id)
        vendas, canal = await buscar_canal(servidor, CANAL_VENDAS_ID), servidor.get_channel(pedido.channel_id)
        try:
            if vendas is not None:
                await vendas.send(view=cartao_registro(pedido, pagamento), allowed_mentions=SEM_MENCOES)
        except discord.HTTPException:
            log.exception("Não consegui registrar a venda %s", id_)
        await self.emitir_comprovante(servidor, id_)
        if canal is None:
            await self._alertar(f"O pedido **#{id_}** foi pago, mas o canal dele não existe mais. Falem com <@{pedido.user_id}> para entregar.")
            return
        await self._parar_pix(canal, pedido, pagamento, texto)
        await self._atualizar_cartao(servidor, id_)
        try:
            await canal.send(
                view=cartao_pago(pedido, pagamento),
                allowed_mentions=discord.AllowedMentions(
                    everyone=False, roles=[discord.Object(CARGO_VENDEDOR_ID)] if not pedido.teste else False,
                    users=[discord.Object(pedido.user_id), discord.Object(pedido.vendedor_id or 0)],
                ),
            )
        except discord.HTTPException:
            log.exception("Não consegui avisar o pagamento do pedido %s", id_)

    async def emitir_comprovante(self, servidor: discord.Guild, id_: int, *, novo: bool = False) -> bool:
        """Um comprovante por venda. Na entrega e na devolução, a mesma mensagem é atualizada."""
        pedido, canal = await self.loja.pedido(id_), await buscar_canal(servidor, CANAL_COMPROVANTES_ID)
        if canal is not None:
            pagamento = await self.caixa.paga(id_)
            resumido = aberto_a_membros(canal, pedido.user_id)
            view = cartao_comprovante(pedido, pagamento, await self.loja.aceite(id_), resumido=resumido)
            salvo = await self.loja.ajuste(servidor.id, f"comprovante:{id_}")
            try:
                if salvo and not novo:
                    try:
                        await canal.get_partial_message(int(salvo)).edit(view=view, allowed_mentions=SEM_MENCOES)
                        return True
                    except discord.NotFound:
                        log.info("O comprovante do pedido %s foi apagado. Vou enviar outro.", id_)
                mensagem = await canal.send(view=view, allowed_mentions=SEM_MENCOES)
                await self.loja.ajustar(servidor.id, f"comprovante:{id_}", str(mensagem.id))
                return True
            except discord.HTTPException:
                log.exception("Não consegui enviar o comprovante do pedido %s", id_)
        await self._alertar(
            f"Não consegui enviar o comprovante do pedido **#{id_}** em <#{CANAL_COMPROVANTES_ID}>. A venda está registrada. "
            f"Confiram se eu posso ver e escrever lá e usem `!comprovante {id_}`."
        )
        return False

    async def _alertar(self, texto: str) -> None:
        """Coisas de dinheiro que só gente resolve: gerência, chamando Sants e Queiroz."""
        canal = self.bot.get_channel(CANAL_GERENCIA_ID)
        log.error("Alerta da loja: %s", texto)
        if canal is None:
            return
        try:
            await canal.send(
                view=criar_aviso(f"{' '.join(f'<@{id_}>' for id_ in CHEFES)}\n{texto}", titulo="🚨 Pix da Storeclub"),
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(id_) for id_ in CHEFES]),
            )
        except discord.HTTPException:
            log.exception("Não consegui avisar a gerência")

    # Encerrar --------------------------------------------------------------------
    async def cancelar(self, pedido: LojaPedido, quem: str) -> str:
        """Cancela o pedido e a cobrança no banco. Se o dinheiro caiu antes, a compra vale."""
        async with self._so_um(pedido.id):
            if await self._derrubar(pedido):
                return "O pagamento caiu antes do cancelamento, então a compra foi confirmada. Para desistir, fale com a equipe."
            fechou = await self._encerrar(await self.loja.pedido(pedido.id), CANCELADO, quem)
        return "Pedido cancelado." if fechou else "Esse pedido não está mais aberto."

    async def _encerrar(self, pedido: LojaPedido, status: str, quem: str) -> bool:
        if not await self.loja.mudar(pedido, PAGO if status == CONCLUIDO else ABERTO, status):
            return False
        self.pedidos.discard(pedido.channel_id)
        pedido = await self.loja.pedido(pedido.id)
        servidor = self.bot.get_guild(pedido.guild_id)
        if servidor is None:
            return True
        canal = servidor.get_channel(pedido.channel_id)
        if status == CONCLUIDO:
            await self.emitir_comprovante(servidor, pedido.id)
        # Antes de mostrar "Apagar canal": se alguém apagasse no meio, a conversa se perderia.
        if status == CANCELADO:
            vendas = await buscar_canal(servidor, CANAL_VENDAS_ID)
            try:
                if vendas is not None:
                    await vendas.send(view=cartao_registro(pedido), allowed_mentions=SEM_MENCOES)
            except discord.HTTPException:
                log.exception("Não consegui registrar o cancelamento do pedido %s", pedido.id)
        if canal is None:
            return True
        await self._guardar_conversa(canal, pedido, quem)
        if status == CANCELADO:
            await self._parar_pix(canal, pedido, await self.caixa.atual(pedido.id), "Este pedido foi cancelado. **Não pague por ele.**")
        try:
            await canal.send(
                view=cartao_encerrado(pedido, quem),
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(pedido.user_id)]),
            )
        except discord.HTTPException:
            log.exception("Não consegui avisar o fim do pedido %s", pedido.id)
        await self._trocar_cartao(canal, pedido, cartao("Atendimento encerrado", "O resumo está no fim do canal."), [])
        # Depois da entrega, a pessoa ainda pode escrever se algo deu errado.
        if status == CANCELADO:
            await self._fechar_escrita(canal, pedido.user_id)
        return True

    async def _guardar_conversa(self, canal: discord.TextChannel, pedido: LojaPedido, quem: str) -> bool:
        """A conversa só vai para onde o cliente não enxerga."""
        destino = await buscar_canal(canal.guild, CANAL_VENDAS_ID)
        if destino is None or aberto_a_membros(destino, pedido.user_id):
            destino = await buscar_canal(canal.guild, CANAL_GERENCIA_ID)
        if destino is None:
            return False
        nome = f"pedido-{pedido.id}.txt"
        try:
            await destino.send(
                view=cartao(f"📄 Conversa do pedido #{pedido.id}", quem, arquivo=nome),
                file=await transcrever(canal, nome), allowed_mentions=SEM_MENCOES,
            )
        except discord.HTTPException:
            log.exception("Não consegui guardar a conversa do pedido %s", pedido.id)
            return False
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

    async def _atualizar_cartao(self, servidor: discord.Guild, id_: int) -> None:
        pedido = await self.loja.pedido(id_)
        canal = servidor.get_channel(pedido.channel_id)
        if canal is None:
            return
        cliente = servidor.get_member(pedido.user_id)
        tem_banner = BANNER_STORECLUB.is_file()
        view = cartao_pedido(
            pedido, vantagem=vantagem_de(cliente),
            imagem_url=f"attachment://{BANNER_STORECLUB.name}" if tem_banner else None,
            pagamento=await self.caixa.atual(id_), aceite=await self.loja.aceite(id_),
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
        if pedido.status in ANDAMENTO or canal is None:
            await dizer(interaction, "Encerre o pedido antes de apagar o canal.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        # Depois da entrega ainda dá para conversar: guarda a versão final.
        if pedido.status != CANCELADO and not await self._guardar_conversa(canal, pedido, f"Canal apagado por {interaction.user.mention}."):
            await dizer(interaction, "Não consegui guardar a conversa, então não apaguei. Confira minhas permissões no canal de vendas.")
            return
        await dizer(interaction, "Apagando o canal.")
        try:
            await canal.delete(reason=f"Pedido #{pedido.id} apagado por {interaction.user.id}")
        except discord.HTTPException:
            log.exception("Não consegui apagar o canal do pedido %s", pedido.id)

    async def avaliar(self, interaction: discord.Interaction, id_: int, nota: int, comentario: str) -> None:
        if not await self.loja.avaliar(id_, nota, comentario):
            await dizer(interaction, "Essa compra já foi avaliada.")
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
        await dizer(interaction, "Obrigada pela avaliação! 💜")

    @commands.command(name="pedido")
    @commands.check(exigir_gestor)
    async def pedido(self, ctx: commands.Context, numero: int) -> None:
        """Situação de um pedido, com o número do Pix para achar no extrato."""
        if aberto_a_membros(ctx.channel):
            await responder(ctx, "Aqui todo mundo veria os dados da compra. Use em um canal que só a equipe vê.")
            return
        pedido = await self.loja.pedido(numero) if 0 < numero < 2**31 else None
        if pedido is None or pedido.guild_id != ctx.guild.id:
            await responder(ctx, "Não encontrei esse pedido.")
            return
        view = cartao_consulta(pedido, await self.caixa.atual(numero), await self.loja.aceite(numero))
        await ctx.send(view=view, allowed_mentions=SEM_MENCOES)

    @commands.command(name="comprovante")
    @commands.check(exigir_gestor)
    async def comprovante(self, ctx: commands.Context, numero: int) -> None:
        """Envia de novo o comprovante de uma venda ao canal de comprovantes."""
        pedido = await self.loja.pedido(numero) if 0 < numero < 2**31 else None
        if pedido is None or pedido.guild_id != ctx.guild.id or pedido.status not in VENDIDO:
            await responder(ctx, "Não encontrei uma venda paga com esse número.")
        elif await self.emitir_comprovante(ctx.guild, numero, novo=True):
            await responder(ctx, f"Comprovante do pedido **#{numero}** enviado em <#{CANAL_COMPROVANTES_ID}>.")
        else:
            await responder(ctx, f"❌ Não consegui escrever em <#{CANAL_COMPROVANTES_ID}>. Preciso de **Ver canal** e **Enviar mensagens**.")

    # Golpes ----------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, mensagem: discord.Message) -> None:
        """Ninguém cobra por fora: nem um vendedor desonesto, nem uma conta invadida."""
        if mensagem.author.bot or mensagem.guild is None or mensagem.channel.id not in self.pedidos:
            return
        pedido = await self.loja.do_canal(mensagem.channel.id)
        if pedido is None:
            return
        codigo = CODIGO_PIX.search(mensagem.content) is not None
        # O cliente pode mandar a chave dele, para uma devolução. Da equipe, é cobrança por fora.
        if not codigo and (mensagem.author.id == pedido.user_id or not PARECE_CHAVE.search(mensagem.content)):
            return
        atual = await self.caixa.atual(pedido.id)
        if codigo and atual is not None and atual.codigo and atual.codigo in mensagem.content:
            return
        if codigo:
            try:
                await mensagem.delete()
            except discord.HTTPException:
                log.warning("Não consegui apagar um código Pix de fora no pedido %s", pedido.id)
        await mensagem.channel.send(
            view=criar_aviso(
                f"⚠️ <@{pedido.user_id}>, pague **só** pelo Pix que eu gerar, no cartão com QR Code. "
                "Chave ou código mandado por outra pessoa não é da loja."
            ),
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(pedido.user_id)]),
        )
        if mensagem.author.id != pedido.user_id:
            await self._alertar(
                f"{mensagem.author.mention} mandou {'um código' if codigo else 'o que parece uma chave'} Pix em {mensagem.channel.mention}, "
                f"no pedido **#{pedido.id}**. Pode ser cobrança por fora: confiram."
            )

    @commands.Cog.listener()
    async def on_message_edit(self, antes: discord.Message, depois: discord.Message) -> None:
        """Sem isto, bastaria mandar um "oi" e trocar pela chave depois."""
        if antes.content != depois.content:
            await self.on_message(depois)

    # Acompanhamento --------------------------------------------------------------
    @tasks.loop(minutes=15)
    async def rotina(self) -> None:
        try:
            for pagamento in await self.caixa.esquecidas():
                async with self._so_um(pagamento.pedido_id):
                    await self._tratar(pagamento, Achado.PAGOU)
            for pedido in await self.loja.em_andamento():
                try:
                    await self._acompanhar(pedido)
                except Exception:
                    log.exception("Falha ao acompanhar o pedido %s", pedido.id)
            if self.caixa.efi is not None and time.monotonic() >= self._ver_devolucoes:
                self._ver_devolucoes = time.monotonic() + CONFERIR_DEVOLUCOES
                await self._procurar_devolucoes()
        except Exception:
            log.exception("Falha na rotina da loja")

    @rotina.before_loop
    @conferir_pix.before_loop
    async def _aguardar(self) -> None:
        await self.bot.wait_until_ready()

    async def _acompanhar(self, pedido: LojaPedido) -> None:
        servidor, agora = self.bot.get_guild(pedido.guild_id), time.time()
        if servidor is None or servidor.unavailable or agora - pedido.criado_em < 300:
            return
        canal = servidor.get_channel(pedido.channel_id)
        if canal is None:
            await self._canal_sumiu(pedido)
            return
        parado = agora - (pedido.encerrado_em if pedido.status == PAGO else pedido.criado_em)
        esperando = pedido.status == PAGO or pedido.vendedor_id is None
        if parado < COBRAR_EQUIPE or not esperando or pedido.lembrado or pedido.teste:
            return
        await self.loja.atualizar(pedido.id, lembrado=True)
        cargos = [discord.Object(CARGO_VENDEDOR_ID), discord.Object(CARGO_CHEFE_VENDAS_ID)]
        falta = "este pedido já foi **pago** e ainda não foi entregue" if pedido.status == PAGO else "este pedido ainda espera alguém assumir"
        await canal.send(
            view=criar_aviso(f"<@&{CARGO_VENDEDOR_ID}> <@&{CARGO_CHEFE_VENDAS_ID}>, {falta}."),
            allowed_mentions=discord.AllowedMentions(everyone=False, users=False, roles=cargos),
        )

    async def _canal_sumiu(self, pedido: LojaPedido) -> None:
        if pedido.status == ABERTO:
            await self.cancelar(pedido, "O canal foi apagado.")
        elif await self._encerrar(pedido, CONCLUIDO, "O canal foi apagado."):
            await self._alertar(
                f"O canal do pedido **#{pedido.id}** foi apagado depois do pagamento e antes da entrega. "
                f"Confiram com <@{pedido.user_id}> se ele recebeu."
            )

    async def _procurar_devolucoes(self) -> None:
        """A devolução é feita no app do Efí. Aqui ela só sai da conta das vendas."""
        for pagamento in await self.caixa.pagas_recentes():
            try:
                valor = await self.caixa.devolucao(pagamento)
            except EfiErro as erro:
                log.warning("Parei de procurar devoluções: %s", erro)
                return
            if not valor:
                continue
            pedido, total = await self.loja.pedido(pagamento.pedido_id), pagamento.devolvido + valor >= pagamento.valor
            if total:
                await self.loja.mudar(pedido, pedido.status, DEVOLVIDO)
                self.pedidos.discard(pedido.channel_id)
            else:
                await self.loja.atualizar(pedido.id, valor=pagamento.valor - pagamento.devolvido - valor)
            servidor = self.bot.get_guild(pedido.guild_id)
            if servidor is None:
                continue
            await self.emitir_comprovante(servidor, pedido.id)
            vendas = await buscar_canal(servidor, CANAL_VENDAS_ID)
            if vendas is not None:
                await vendas.send(
                    view=cartao(
                        f"↩️ Devolução • pedido #{pedido.id}",
                        f"{reais(valor)} devolvidos para <@{pedido.user_id}>. {'A venda saiu do total.' if total else 'O total foi corrigido.'}",
                    ),
                    allowed_mentions=SEM_MENCOES,
                )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, canal: discord.abc.GuildChannel) -> None:
        if canal.id in self.pedidos and (pedido := await self.loja.do_canal(canal.id)):
            await self._canal_sumiu(pedido)

    @commands.Cog.listener()
    async def on_member_remove(self, membro: discord.Member) -> None:
        for pedido in await self.loja.em_andamento(membro.guild.id, membro.id):
            if pedido.status == ABERTO:
                await self.cancelar(pedido, "A pessoa saiu do servidor.")
            else:
                await self._alertar(
                    f"<@{membro.id}> saiu do servidor com o pedido **#{pedido.id}** pago e não entregue. Vejam se é caso de devolver."
                )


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
