"""Proteção do servidor: apaga spam e golpe e avisa a gerência, que decide o que fazer."""

import logging
import time
from collections import defaultdict
from datetime import timedelta

import discord
from discord.ext import commands, tasks

from ..database import Database
from ..equipe import CANAL_GERENCIA_ID, CHEFES, exigir_gerencia
from ..ia.memoria import Memoria
from ..moderacao.cartoes import VERMELHO, BotaoModeracao, montar
from ..moderacao.casos import APLICADO, DECIDINDO
from ..moderacao.deteccao import CONVITE, Abuso, VigiaEntradas, VigiaMensagens
from ..utils.componentes import responder
from ..utils.envio import buscar_canal
from ..utils.texto import nome_limpo
from .boasvindas import BoasVindas
from .moderacao import Moderacao

log = logging.getLogger(__name__)

AVISAR, AUTOMATICO, DESLIGADA = "avisar", "automatico", "desligada"
MODOS = {
    AVISAR: "apago o spam e aviso vocês, que decidem pelos botões",
    AUTOMATICO: "apago, aplico castigo na hora e pauso os convites em caso de raid",
    DESLIGADA: "não faço nada",
}
# Castigo do modo automático, em minutos.
CASTIGO = {"golpe": 60, "espalhada": 60, "mencoes": 30, "repetida": 10, "flood": 5, "convite": 10}

REPETIR_AVISO = 10 * 60  # não enche a gerência com o mesmo assunto
FAXINA = 15  # segundos apagando o que ainda chega de quem foi pego
SILENCIO_BOAS_VINDAS = 10 * 60
PERMISSOES = {
    "manage_messages": "Gerenciar mensagens (apagar spam)",
    "moderate_members": "Castigar membros",
    "kick_members": "Expulsar membros",
    "ban_members": "Banir membros",
    "manage_guild": "Gerenciar servidor (pausar convites)",
    "view_audit_log": "Ver registro de auditoria",
}


class Protecao(commands.Cog):
    def __init__(self, bot: commands.Bot, database: Database, moderacao: Moderacao, boasvindas: BoasVindas) -> None:
        self.bot = bot
        self.memoria = Memoria(database)
        self.moderacao = moderacao
        self.boasvindas = boasvindas
        self.ajustes: dict[int, dict[str, str]] = {}
        self.mensagens: dict[int, VigiaMensagens] = defaultdict(VigiaMensagens)
        self.entradas: dict[int, VigiaEntradas] = defaultdict(VigiaEntradas)
        self.avisados: dict[tuple, float] = {}
        self.faxina: dict[tuple[int, int], float] = {}
        self.convites: dict[str, int | None] = {}

    async def cog_load(self) -> None:
        self.limpar.start()

    async def cog_unload(self) -> None:
        self.limpar.cancel()

    async def cog_check(self, ctx: commands.Context) -> bool:
        return exigir_gerencia(ctx)

    async def ajustes_de(self, servidor: int) -> dict[str, str]:
        """Fica em memória: isto roda a cada mensagem do servidor."""
        if servidor not in self.ajustes:
            self.ajustes[servidor] = await self.memoria.ajustes(servidor)
        return self.ajustes[servidor]

    def _primeira_vez(self, chave: tuple) -> bool:
        agora = time.monotonic()
        if self.avisados.get(chave, 0) > agora:
            return False
        self.avisados[chave] = agora + REPETIR_AVISO
        return True

    # Mensagens -------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, mensagem: discord.Message) -> None:
        autor = mensagem.author
        if mensagem.guild is None or autor.bot or not isinstance(autor, discord.Member) or self._isento(mensagem):
            return
        ajustes = await self.ajustes_de(mensagem.guild.id)
        if ajustes.get("protecao", AVISAR) == DESLIGADA:
            return
        agora, pessoa = time.monotonic(), (mensagem.guild.id, autor.id)
        abuso = self.mensagens[mensagem.guild.id].conferir(
            agora, autor.id, mensagem.channel.id, mensagem.id, mensagem.content,
            [(anexo.filename, anexo.size) for anexo in mensagem.attachments], len(set(mensagem.raw_mentions)),
        )
        # Em ticket de parceria, mandar o convite é justamente o que pedimos.
        ticket = self.bot.get_cog("Parcerias").e_ticket(mensagem.channel.id)
        if abuso is None and not ticket and ajustes.get("convites") == "bloquear" and await self._convite_de_fora(mensagem):
            abuso = Abuso("convite", "mandou convite de outro servidor", ((mensagem.channel.id, mensagem.id),))
        if abuso is not None:
            await self._conter(mensagem, abuso, ajustes)
        elif self.faxina.get(pessoa, 0) > agora:
            await self._apagar(mensagem.guild, ((mensagem.channel.id, mensagem.id),))

    @commands.Cog.listener()
    async def on_message_edit(self, antes: discord.Message, depois: discord.Message) -> None:
        """Golpe escondido em uma edição também conta."""
        if antes.content != depois.content:
            await self.on_message(depois)

    @staticmethod
    def _isento(mensagem: discord.Message) -> bool:
        permissoes = mensagem.channel.permissions_for(mensagem.author)
        return (
            mensagem.author.id in CHEFES
            or mensagem.channel.id == CANAL_GERENCIA_ID
            or permissoes.manage_messages
            or permissoes.administrator
        )

    async def _convite_de_fora(self, mensagem: discord.Message) -> bool:
        for codigo in CONVITE.findall(mensagem.content)[:3]:
            if codigo not in self.convites:
                try:
                    convite = await self.bot.fetch_invite(codigo, with_counts=False)
                    self.convites[codigo] = convite.guild.id if convite.guild else None
                except discord.NotFound:
                    self.convites[codigo] = None
                except discord.HTTPException:
                    continue
            if self.convites[codigo] not in (None, mensagem.guild.id):
                return True
        return False

    async def _conter(self, mensagem: discord.Message, abuso: Abuso, ajustes: dict[str, str]) -> None:
        servidor, autor = mensagem.guild, mensagem.author
        self.mensagens[servidor.id].esquecer(autor.id)
        self.faxina[(servidor.id, autor.id)] = time.monotonic() + FAXINA
        apagadas = await self._apagar(servidor, abuso.mensagens)
        log.warning("Proteção: %s %s (%s apagadas)", autor.id, abuso.motivo, apagadas)

        feito = f"Apaguei {apagadas} mensagem(ns)." if apagadas else "Não consegui apagar: me falta **Gerenciar mensagens**."
        if ajustes.get("protecao") == AUTOMATICO:
            feito += " " + await self._castigar(autor, abuso)
        if not self._primeira_vez(("abuso", servidor.id, autor.id)):
            return
        trecho = discord.utils.escape_markdown(mensagem.content or "(só anexo)")[:400]
        if (suporte := self.bot.get_cog("Suporte")) and suporte.e_ticket(mensagem.channel.id):
            trecho = "(conteúdo de atendimento privado omitido)"
        entrou = f"<t:{int(autor.joined_at.timestamp())}:R>" if autor.joined_at else "há tempo desconhecido"
        texto = (
            f"<@{autor.id}> (`{autor.name}`, `{autor.id}`) {abuso.motivo} em {mensagem.channel.mention}.\n"
            f"Entrou {entrou}, conta criada <t:{int(autor.created_at.timestamp())}:R>.\n\n"
            # Sem clicar por acidente no que ela acabou de apagar.
            f">>> {trecho.replace('://', ':// ')}"
        )
        botoes = (BotaoModeracao("castigar", autor.id), BotaoModeracao("banir", autor.id), BotaoModeracao("engano", autor.id))
        await self._avisar(servidor, "🛡️ Peguei um spam", f"{feito}\n{texto}", botoes)

    async def _castigar(self, autor: discord.Member, abuso: Abuso) -> str:
        minutos = CASTIGO[abuso.tipo]
        if erro := self.moderacao.impedimento(autor.guild, autor.guild.me, autor, "castigar"):
            return f"Não apliquei castigo: {erro}"
        certo, detalhe = await self.moderacao.aplicar(
            autor.guild, autor.id, "castigar", motivo=abuso.motivo, minutos=minutos, registro=f"Proteção: {abuso.motivo}"
        )
        if not certo:
            return detalhe
        caso = await self.moderacao.casos.abrir(
            servidor=autor.guild.id, alvo=autor.id, nome=autor.name, medida="castigar", motivo=abuso.motivo,
            minutos=minutos, pedido_por=autor.guild.me.id, situacao=DECIDINDO,
        )
        await self.moderacao.casos.concluir(caso.id, APLICADO)
        return f"Castigo de {minutos} min aplicado (caso #{caso.id})."

    @staticmethod
    async def _apagar(servidor: discord.Guild, mensagens: tuple[tuple[int, int], ...]) -> int:
        por_canal: dict[int, list[discord.Object]] = defaultdict(list)
        for canal_id, mensagem_id in dict.fromkeys(mensagens):
            por_canal[canal_id].append(discord.Object(mensagem_id))
        total = 0
        for canal_id, itens in por_canal.items():
            canal = servidor.get_channel_or_thread(canal_id)
            if canal is None:
                continue
            try:
                await canal.delete_messages(itens, reason="Proteção: spam")
                total += len(itens)
            except discord.HTTPException as erro:
                log.error("Não consegui apagar spam no canal %s: %s", canal_id, erro.text or erro.status)
        return total

    async def _avisar(
        self, servidor: discord.Guild, titulo: str, texto: str, botoes: tuple[BotaoModeracao, ...], *, chamar: bool = False
    ) -> None:
        canal = await buscar_canal(servidor, CANAL_GERENCIA_ID)
        if canal is None:
            return
        view = montar(titulo, texto, cor=VERMELHO, botoes=botoes)
        if chamar:
            view.add_item(discord.ui.TextDisplay(" ".join(f"<@{id_}>" for id_ in CHEFES)))
        try:
            await canal.send(
                view=view,
                allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(id_) for id_ in CHEFES] if chamar else False, roles=False, everyone=False
                ),
            )
        except discord.HTTPException:
            log.exception("Não consegui avisar a gerência")

    # Entradas --------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_member_join(self, membro: discord.Member) -> None:
        servidor = membro.guild
        ajustes = await self.ajustes_de(servidor.id)
        modo = ajustes.get("protecao", AVISAR)
        if membro.bot or modo == DESLIGADA:
            return
        idade = (discord.utils.utcnow() - membro.created_at).total_seconds() / 86400
        motivo = self.entradas[servidor.id].registrar(time.monotonic(), membro.id, idade)
        if motivo is None:
            return
        # Dezenas de boas-vindas com banner só ajudariam a encher o chat.
        self.boasvindas.pausar(SILENCIO_BOAS_VINDAS)
        if not self._primeira_vez(("raid", servidor.id)):
            return
        log.warning("Possível raid: %s", motivo)
        texto = f"{motivo}. Parei as boas-vindas por 10 minutos."
        botao = BotaoModeracao("pausar")
        if modo == AUTOMATICO:
            ate = discord.utils.utcnow() + timedelta(hours=1)
            try:
                await servidor.edit(invites_disabled_until=ate, reason=f"Proteção: {motivo}")
                texto += f"\n**Convites pausados** até <t:{int(ate.timestamp())}:t>."
                botao = BotaoModeracao("retomar")
            except discord.HTTPException:
                texto += "\nTentei pausar os convites, mas me falta **Gerenciar servidor**."
        await self._avisar(servidor, "🚨 Isso está com cara de raid", texto, (botao,), chamar=True)

    # Manutenção ------------------------------------------------------------------
    @tasks.loop(minutes=5)
    async def limpar(self) -> None:
        agora = time.monotonic()
        for vigia in self.mensagens.values():
            vigia.limpar(agora)
        for tabela in (self.avisados, self.faxina):
            for chave in [chave for chave, ate in tabela.items() if ate < agora]:
                del tabela[chave]
        if len(self.convites) > 500:
            self.convites.clear()

    @commands.command(name="protecao")
    @commands.has_guild_permissions(manage_guild=True)
    async def protecao(self, ctx: commands.Context, acao: str = "", valor: str = "") -> None:
        """`!protecao avisar|automatico|desligada` ou `!protecao convites bloquear|liberar`."""
        acao = acao.lower().replace("á", "a")
        valor = valor.lower()
        if acao == "convites" and valor in ("bloquear", "liberar"):
            await self._ajustar(ctx.guild.id, convites=valor)
        elif acao in MODOS:
            await self._ajustar(ctx.guild.id, protecao=acao)
        elif acao:
            raise commands.BadArgument
        ajustes = await self.ajustes_de(ctx.guild.id)
        modo = ajustes.get("protecao", AVISAR)
        minhas = ctx.guild.me.guild_permissions
        faltam = [nome for chave, nome in PERMISSOES.items() if not getattr(minhas, chave)]
        p = ctx.clean_prefix
        await responder(
            ctx,
            f"**Modo:** {modo}: {MODOS[modo]}\n"
            f"**Convites de outros servidores:** {'bloqueados' if ajustes.get('convites') == 'bloquear' else 'liberados'}\n"
            f"**Permissões que me faltam:** {', '.join(faltam) or 'nenhuma, tô armada até os dentes'}\n\n"
            "**O que eu pego:** link de golpe, mesma mensagem repetida ou espalhada por canais, enxurrada de mensagens, "
            "menção em massa e muita gente entrando de uma vez. Quem tem **Gerenciar mensagens** fica de fora.\n\n"
            f"-# `{p}protecao avisar`, `automatico` ou `desligada` • `{p}protecao convites bloquear` ou `liberar`",
            titulo=f"Proteção do servidor, por {nome_limpo(ctx.guild.me)}",
        )

    async def _ajustar(self, servidor: int, **valores: str) -> None:
        await self.memoria.ajustar(servidor, **valores)
        self.ajustes.pop(servidor, None)
