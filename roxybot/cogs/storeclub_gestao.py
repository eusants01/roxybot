"""Gestão da Storeclub: cupons, produtos, divulgação e resumo das vendas. Só Sants, Queiroz e Chefe de Vendas."""

import asyncio
import logging
import re
import time

import discord
from discord.ext import commands

from ..database import Database
from ..equipe import CANAL_LOJA_ID, CANAL_PROMOCOES_ID, CANAL_VENDAS_ID
from ..loja.banco import DIA, Loja
from ..loja.caixa import Caixa
from ..loja.cartoes import (
    MAX_CUPONS,
    MAX_PRODUTOS,
    FormularioCupom,
    FormularioEscolher,
    FormularioProduto,
    cartao,
    cartao_gestao,
    texto_resumo,
    texto_seguro,
)
from ..loja.dinheiro import ler_reais, reais
from ..loja.equipe import CARGO_CHEFE_VENDAS_ID, aberto_a_membros, e_gestor, exigir_gestor
from ..utils.componentes import criar_aviso, dizer, responder
from ..utils.envio import buscar_canal

log = logging.getLogger(__name__)

# Criado só na primeira vez que a loja liga. Depois, quem manda é o !painel-cupons.
PRIMEIRO_CUPOM = ("STORECLUB5", 5)
CODIGO = re.compile(r"[A-Z0-9_-]{3,20}")
SEM_MENCOES = discord.AllowedMentions.none()


class StoreclubGestao(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database, caixa: Caixa) -> None:
        self.bot = bot
        self.database = database
        self.caixa = caixa
        self.loja = Loja(database)
        self._gestao = asyncio.Lock()

    async def garantir_cupom(self, servidor: discord.Guild) -> None:
        await self.loja.criar_primeiro_cupom(servidor.id, *PRIMEIRO_CUPOM)

    def _situacao_do_pix(self) -> str:
        if self.caixa.efi is None:
            return "❌ Desligado: faltam as credenciais do Efí Bank no Railway."
        if self.caixa.efi.homologacao:
            return "🧪 Modo de testes do banco: só `!teste-pedido` funciona."
        return "✅ Ligado ao Efí Bank. A compra só é confirmada quando o dinheiro cai."

    async def apertou(self, interaction: discord.Interaction, acao: str) -> None:
        """Conferido a cada clique: quem perdeu o cargo perde o painel na hora."""
        if e_gestor(interaction.user):
            await self._gerir(interaction, acao)
        else:
            await dizer(interaction, f"Esse painel é só do **Sants**, do **Queiroz** e de <@&{CARGO_CHEFE_VENDAS_ID}>.")

    @commands.command(name="painel-cupons", aliases=["painel-gestao"])
    @commands.check(exigir_gestor)
    async def painel_cupons(self, ctx: commands.Context) -> None:
        """Gestão de cupons e produtos. Fica no canal onde o comando foi usado."""
        if aberto_a_membros(ctx.channel):
            await responder(
                ctx, "Aqui todo mundo veria os cupons secretos. Use em um canal que só a equipe vê."
            )
            return
        await self.garantir_cupom(ctx.guild)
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
        return cartao_gestao(cupons, await self.loja.produtos(servidor.id), self._situacao_do_pix())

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
            await self.bot.get_cog("Storeclub").publicar_vitrine(canal)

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
            await dizer(interaction, "Não há nada na lista.")
            await self._atualizar_gestao(servidor)
            return
        await interaction.response.send_modal(FormularioEscolher(self, acao, aviso, opcoes[:25]))

    async def salvar_cupom(
        self, interaction: discord.Interaction, codigo: str, desconto: str, limite: str, dias: str, publico: bool
    ) -> None:
        if not e_gestor(interaction.user):
            await dizer(interaction, "Você não pode mais mexer nos cupons.")
            return
        codigo, desconto, limite, dias = codigo.strip().upper(), desconto.strip().rstrip("% "), limite.strip(), dias.strip()
        if not CODIGO.fullmatch(codigo):
            await dizer(interaction, "O código precisa ter de 3 a 20 letras sem acento, números, `-` ou `_`. Exemplo: `VERAO10`.")
            return
        if not _inteiro(desconto, 1, 100):
            await dizer(interaction, "O desconto precisa ser um número inteiro de **1** a **100**.")
            return
        if (limite and not _inteiro(limite, 1, 99_999)) or (dias and not _inteiro(dias, 1, 365)):
            await dizer(interaction, "O limite de usos e a validade precisam ser números. A validade vai até **365** dias.")
            return
        servidor = interaction.guild
        atuais = {cupom.codigo for cupom in await self.loja.cupons(servidor.id)}
        if codigo not in atuais and len(atuais) >= MAX_CUPONS:
            await dizer(interaction, f"Já são {MAX_CUPONS} cupons ativos. Remova algum antes.")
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
        await dizer(
            interaction, f"Cupom `{codigo}` {'criado' if novo else 'atualizado'}: **{int(desconto)}%**, {', '.join(detalhes)}."
        )

    async def salvar_produto(self, interaction: discord.Interaction, nome: str, preco: str, descricao: str) -> None:
        if not e_gestor(interaction.user):
            await dizer(interaction, "Você não pode mais mexer nos produtos.")
            return
        nome, valor = " ".join(nome.split()), ler_reais(preco) if preco.strip() else None
        if preco.strip() and valor is None:
            await dizer(interaction, "Não entendi esse preço. Escreva como `25` ou `25,90`.")
            return
        servidor = interaction.guild
        atuais = {produto.nome.casefold() for produto in await self.loja.produtos(servidor.id)}
        if len(nome) < 2 or (nome.casefold() not in atuais and len(atuais) >= MAX_PRODUTOS):
            await dizer(interaction, "Escreva o nome do produto." if len(nome) < 2 else f"Já são {MAX_PRODUTOS} produtos. Remova algum antes.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        novo = await self.loja.salvar_produto(servidor.id, nome, valor, descricao)
        visivel = texto_seguro(nome, 80)
        preco_visivel = reais(valor) if valor is not None else "valor a combinar"
        await self._anotar(servidor, f"📦 {interaction.user.mention} {'adicionou' if novo else 'atualizou'} **{visivel}**: {preco_visivel}.")
        await self._atualizar_gestao(servidor)
        await self._atualizar_vitrine(servidor)
        await dizer(interaction, f"**{visivel}** {'adicionado' if novo else 'atualizado'}: {preco_visivel}.")

    async def escolheu(self, interaction: discord.Interaction, acao: str, valor: str) -> None:
        if not e_gestor(interaction.user):
            await dizer(interaction, "Você não pode mais mexer na loja.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        servidor = interaction.guild
        if acao == "divulgar":
            await dizer(interaction, await self._divulgar(servidor, valor))
            return
        if acao == "tiracupom":
            async with self.bot.get_cog("Storeclub").trava:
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
        await dizer(interaction, f"Removi {nome}." if removeu else "Isso já tinha sido removido.")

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
        if canal is None or aberto_a_membros(canal):
            return
        try:
            await canal.send(view=criar_aviso(texto), allowed_mentions=SEM_MENCOES)
        except discord.HTTPException:
            log.warning("Não consegui anotar a mudança em %s", CANAL_VENDAS_ID)

    @commands.command(name="vendas")
    @commands.check(exigir_gestor)
    async def vendas(self, ctx: commands.Context, dias: commands.Range[int, 1, 365] = 30) -> None:
        """Vendas, valores, vendedores e cupons do período. Testes não contam."""
        if aberto_a_membros(ctx.channel):
            await responder(ctx, "Aqui todo mundo veria os valores. Use em um canal que só a equipe vê.")
            return
        blocos = texto_resumo(await self.loja.resumo(ctx.guild.id, dias))
        await ctx.send(view=cartao(f"💰 Vendas dos últimos {dias} dias", *blocos), allowed_mentions=SEM_MENCOES)


def _inteiro(texto: str, minimo: int, maximo: int) -> bool:
    return texto.isascii() and texto.isdigit() and minimo <= int(texto) <= maximo
