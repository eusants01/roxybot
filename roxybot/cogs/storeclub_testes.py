"""Testes da Storeclub, para a chefia conferir tudo antes de vender."""

import logging
import secrets
import time

import discord
from discord.ext import commands

from ..database import Database
from ..equipe import (
    CANAL_AVALIACOES_ID,
    CANAL_COMPROVANTES_ID,
    CANAL_LOJA_ID,
    CANAL_PROMOCOES_ID,
    CANAL_VENDAS_ID,
    CATEGORIA_LOJA_ID,
)
from ..loja.banco import PAGO, Loja
from ..loja.caixa import Caixa
from ..loja.cartoes import cartao_comprovante, cartao_registro
from ..loja.dinheiro import com_desconto, reais
from ..loja.efi import PERMISSOES, EfiErro
from ..loja.equipe import CARGO_CHEFE_VENDAS_ID, CARGO_VENDEDOR_ID, exigir_gestor
from ..models import LojaPagamento, LojaPedido
from ..utils.componentes import responder
from ..utils.envio import buscar_canal
from . import storeclub

log = logging.getLogger(__name__)

PRECO_DO_TESTE = 1_00
# Dias antes do vencimento do certificado do banco.
AVISAR_CERTIFICADO = 30
SEM_MENCOES = discord.AllowedMentions.none()


class StoreclubTestes(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database, caixa: Caixa, responsavel: str = "") -> None:
        self.bot = bot
        self.caixa = caixa
        self.responsavel = responsavel
        self.loja = Loja(database)

    async def conferir(self, servidor: discord.Guild) -> list[tuple[bool, str]]:
        """Cada item que a loja precisa para funcionar, e se está certo."""
        eu, itens = servidor.me, []
        itens.append(
            (storeclub.BANNER_STORECLUB.is_file(), "Banner `assets/banners/storeclub.png`: se faltar, rode `git add -A`, commit e push.")
        )
        for canal_id, nome in (
            (CANAL_LOJA_ID, "vitrine"), (CANAL_VENDAS_ID, "registro de vendas"),
            (CANAL_COMPROVANTES_ID, "comprovantes"), (CANAL_PROMOCOES_ID, "promoções"), (CANAL_AVALIACOES_ID, "avaliações"),
        ):
            canal = servidor.get_channel(canal_id)
            la = canal.permissions_for(eu) if canal else discord.Permissions.none()
            certo = la.view_channel and la.send_messages and la.attach_files and la.read_message_history
            itens.append(
                (certo, f"<#{canal_id}> ({nome}): **Ver canal**, **Enviar mensagens**, **Anexar arquivos** e **Ver histórico**.")
            )
        for canal_id in (CANAL_VENDAS_ID, CANAL_COMPROVANTES_ID):
            if (canal := servidor.get_channel(canal_id)) is not None:
                fechado = not canal.permissions_for(servidor.default_role).view_channel
                itens.append((fechado, f"<#{canal_id}> fechado para os membros: lá aparecem cliente e valor."))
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
        itens += self._conferir_pix()
        return itens

    def _conferir_pix(self) -> list[tuple[bool, str]]:
        """O que dá para saber sem chamar o banco. O !teste-pix vai até lá."""
        efi = self.caixa.efi
        if efi is None:
            return [(False, f"Pix do Efí Bank: {self.caixa.problema}")]
        return [
            (not efi.homologacao, "Pix em **produção**. No modo de testes do banco, vendas reais ficam bloqueadas."),
            (
                efi.dias_do_certificado > AVISAR_CERTIFICADO,
                f"Certificado do Efí válido até <t:{int(efi.certificado_vence.timestamp())}:d>. Perto disso, gere outro.",
            ),
            (bool(self.responsavel), "`LOJA_RESPONSAVEL` no Railway: nome, CPF ou CNPJ e contato de quem vende, para os termos."),
        ]

    @commands.command(name="teste-loja")
    @commands.check(exigir_gestor)
    async def teste_loja(self, ctx: commands.Context) -> None:
        """Confere canais, permissões, cargos e banner, sem publicar nada."""
        itens = await self.conferir(ctx.guild)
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
        """Manda um registro e um comprovante de exemplo aos canais deles. Não entra na soma."""
        agora = int(time.time())
        exemplo = LojaPedido(
            id=0, guild_id=ctx.guild.id, user_id=ctx.author.id, channel_id=0, produto="Cargo personalizado", detalhes="",
            preco=20_00, cupom="", desconto=0, valor=20_00, vendedor_id=ctx.author.id, status=PAGO, teste=True,
            criado_em=agora, encerrado_em=agora,
        )
        pagamento = LojaPagamento(
            pedido_id=0, txid="exemplo", valor=20_00, codigo="", estado="pago", gerado_por=ctx.author.id, criado_em=agora,
            vence_em=agora, pago_em=agora, e2e="exemplo", devolvido=0,
        )
        linhas = []
        for canal_id, nome, view in (
            (CANAL_VENDAS_ID, "Registro", cartao_registro(exemplo)),
            (CANAL_COMPROVANTES_ID, "Comprovante", cartao_comprovante(exemplo, pagamento, None)),
        ):
            destino = await buscar_canal(ctx.guild, canal_id)
            try:
                if destino is not None:
                    await destino.send(view=view, allowed_mentions=SEM_MENCOES)
                    linhas.append(f"✅ {nome} de teste enviado em <#{canal_id}>.")
                    continue
            except discord.HTTPException:
                log.warning("Sem acesso ao canal %s", canal_id)
            linhas.append(f"❌ {nome}: não consegui escrever em <#{canal_id}>. Preciso de **Ver canal** e **Enviar mensagens**.")
        await responder(ctx, "\n".join(linhas))

    @commands.command(name="teste-pix")
    @commands.check(exigir_gestor)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def teste_pix(self, ctx: commands.Context) -> None:
        """Cria, consulta e cancela uma cobrança de R$ 0,01 no banco. Ninguém paga nada."""
        efi = self.caixa.efi
        if efi is None:
            await responder(ctx, f"❌ Pix desligado: {self.caixa.problema}")
            return
        passo = "entrar no banco"
        try:
            permissoes = await efi.conectar()
            if faltam := PERMISSOES - permissoes:
                raise EfiErro("Faltam permissões na aplicação do Efí: " + ", ".join(f"`{p}`" for p in sorted(faltam)))
            txid = secrets.token_hex(16)
            passo = "criar a cobrança"
            await efi.criar(txid, 1, 300, "Teste da Storeclub")
            passo = "consultar a cobrança"
            cobranca = await efi.consultar(txid)
            # No modo de testes, o banco "paga" na hora, e não há o que cancelar.
            if cobranca is not None and not cobranca.paga:
                passo = "cancelar a cobrança"
                await efi.cancelar(txid)
        except EfiErro as erro:
            await responder(ctx, f"❌ Parei ao {passo}. {erro}", titulo="🧪 Teste do Pix")
            return
        linhas = [
            "✅ Entrei no banco, criei uma cobrança de R$ 0,01, consultei e encerrei.",
            f"**Ambiente:** {'🧪 testes do banco' if efi.homologacao else 'produção'}",
            f"**Certificado:** válido até <t:{int(efi.certificado_vence.timestamp())}:d>",
        ]
        if sobram := permissoes - PERMISSOES:
            linhas.append(
                "⚠️ A chave de acesso tem permissões que a loja não usa. Tire no painel do Efí, para ela não servir para mais nada "
                f"se vazar: {', '.join(f'`{p}`' for p in sorted(sobram)[:20])}"
            )
        await responder(ctx, "\n".join(linhas), titulo="🧪 Teste do Pix")

    @commands.command(name="teste-pedido")
    @commands.check(exigir_gestor)
    @commands.cooldown(1, 15.0, commands.BucketType.guild)
    async def teste_pedido(self, ctx: commands.Context, cupom: str = "") -> None:
        """Abre um pedido de R$ 1,00 em seu nome. Não chama a equipe, não soma nas vendas e devolve o cupom."""
        loja = self.bot.get_cog("Storeclub")
        resposta = await loja.abrir(ctx.author, "Teste da loja", "Pedido de teste.", PRECO_DO_TESTE, cupom, teste=True)
        real = self.caixa.efi is not None and not self.caixa.efi.homologacao
        dinheiro = (
            f"O Pix de {reais(PRECO_DO_TESTE)} é **de verdade** e cai na conta da loja." if real else "Nesse modo, nenhum dinheiro se move."
        )
        await responder(
            ctx,
            f"{resposta}\n-# Lá, toque em Gerar Pix, pague, espere a confirmação, toque em Entreguei e avalie. {dinheiro} "
            "A equipe não é chamada, a venda não soma e o cupom volta a ficar livre.",
        )
