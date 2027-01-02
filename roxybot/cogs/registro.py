"""Registro da administração: quem apagou, puniu ou mudou o quê. Só funciona depois de escolher um canal."""

import logging

import discord
from discord.ext import commands

from ..database import Database
from ..equipe import CANAL_GERENCIA_ID
from ..ia.memoria import Memoria
from ..moderacao.cartoes import CINZA, VERMELHO, montar
from ..utils.componentes import responder
from ..utils.envio import buscar_canal

log = logging.getLogger(__name__)
Acao = discord.AuditLogAction

ACOES = {
    Acao.ban: ("🔨 Banimento", VERMELHO),
    Acao.unban: ("🕊️ Desbanimento", CINZA),
    Acao.kick: ("👢 Expulsão", VERMELHO),
    Acao.member_update: ("🔇 Castigo", VERMELHO),
    Acao.member_role_update: ("🎭 Cargos de um membro", CINZA),
    Acao.role_create: ("➕ Cargo criado", CINZA),
    Acao.role_update: ("✏️ Cargo alterado", CINZA),
    Acao.role_delete: ("🗑️ Cargo apagado", VERMELHO),
    Acao.channel_create: ("➕ Canal criado", CINZA),
    Acao.channel_delete: ("🗑️ Canal apagado", VERMELHO),
    Acao.bot_add: ("🤖 Bot adicionado", VERMELHO),
}


class Registro(commands.Cog):
    def __init__(self, database: Database, bot: commands.Bot | None = None) -> None:
        self.bot = bot
        self.memoria = Memoria(database)
        self.canais: dict[int, int] = {}

    async def _canal(self, servidor: discord.Guild) -> int:
        """ID do canal de registro, ou 0 se ninguém escolheu."""
        if servidor.id not in self.canais:
            self.canais[servidor.id] = int((await self.memoria.ajustes(servidor.id)).get("registro_canal", 0))
        return self.canais[servidor.id]

    async def _anotar(self, servidor: discord.Guild, titulo: str, texto: str, cor: discord.Colour) -> None:
        canal_id = await self._canal(servidor)
        if not canal_id or (canal := await buscar_canal(servidor, canal_id)) is None:
            return
        try:
            await canal.send(
                view=montar(titulo, texto[:3800], cor=cor), allowed_mentions=discord.AllowedMentions.none()
            )
        except discord.HTTPException:
            log.exception("Não consegui escrever no canal de registro")

    def _privado(self, canal_id: int) -> bool:
        suporte = self.bot.get_cog("Suporte") if self.bot else None
        return suporte is not None and suporte.e_ticket(canal_id)

    async def _ignorar(self, mensagem: discord.Message) -> bool:
        """Conversa da gerência não vai para o registro, que pode ter outro público."""
        if mensagem.guild is None or mensagem.author.bot or mensagem.channel.id == CANAL_GERENCIA_ID:
            return True
        if self._privado(mensagem.channel.id):
            return True
        return mensagem.channel.id == await self._canal(mensagem.guild)

    @commands.Cog.listener()
    async def on_message_delete(self, mensagem: discord.Message) -> None:
        if await self._ignorar(mensagem):
            return
        anexos = ", ".join(anexo.filename for anexo in mensagem.attachments)
        texto = f"De <@{mensagem.author.id}> em {mensagem.channel.mention}\n>>> {mensagem.content[:3000] or '(sem texto)'}"
        await self._anotar(mensagem.guild, "🗑️ Mensagem apagada", texto + (f"\nAnexos: {anexos}" if anexos else ""), CINZA)

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, mensagens: list[discord.Message]) -> None:
        if not mensagens or mensagens[0].guild is None or mensagens[0].channel.id == CANAL_GERENCIA_ID:
            return
        if self._privado(mensagens[0].channel.id):
            return
        autores = " ".join(dict.fromkeys(f"<@{mensagem.author.id}>" for mensagem in mensagens))
        trechos = "\n".join(f"- {mensagem.content[:150]}" for mensagem in mensagens[:12] if mensagem.content)
        texto = f"{len(mensagens)} mensagens em {mensagens[0].channel.mention}, de {autores}\n{trechos}"
        await self._anotar(mensagens[0].guild, "🗑️ Mensagens apagadas em lote", texto, CINZA)

    @commands.Cog.listener()
    async def on_message_edit(self, antes: discord.Message, depois: discord.Message) -> None:
        if antes.content == depois.content or await self._ignorar(depois):
            return
        texto = (
            f"De <@{depois.author.id}> em {depois.channel.mention}: [ver mensagem]({depois.jump_url})\n"
            f"**Antes:** {antes.content[:1700] or '(vazia)'}\n**Depois:** {depois.content[:1700]}"
        )
        await self._anotar(depois.guild, "✏️ Mensagem editada", texto, CINZA)

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entrada: discord.AuditLogEntry) -> None:
        """Vem do registro de auditoria do Discord, então sempre diz quem fez."""
        if entrada.action not in ACOES:
            return
        titulo, cor = ACOES[entrada.action]
        linhas = [f"**Por:** <@{entrada.user_id}>"]
        if entrada.target is not None:
            nome = getattr(entrada.target, "name", None) or getattr(entrada.before, "name", None) or "sem nome"
            linhas.append(f"**Alvo:** {nome} (`{entrada.target.id}`)")
        if entrada.action is Acao.member_update:
            if not hasattr(entrada.after, "timed_out_until"):
                return  # Apelido e afins não interessam aqui.
            ate = entrada.after.timed_out_until
            linhas.append(f"**Até:** <t:{int(ate.timestamp())}:f>" if ate else "**Castigo removido**")
        if entrada.action is Acao.member_role_update:
            for rotulo, cargos in (("Ganhou", entrada.after.roles), ("Perdeu", entrada.before.roles)):
                if cargos:
                    linhas.append(f"**{rotulo}:** " + ", ".join(getattr(c, "name", str(c.id)) for c in cargos))
        if entrada.reason:
            linhas.append(f"**Motivo:** {entrada.reason}")
        await self._anotar(entrada.guild, titulo, "\n".join(linhas), cor)

    @commands.command(name="configurar-registro")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def configurar_registro(self, ctx: commands.Context, canal: discord.TextChannel | str) -> None:
        """Escolhe o canal de registro. `desligar` para parar."""
        if isinstance(canal, str):
            if canal.lower() != "desligar":
                raise commands.ChannelNotFound(canal)
            await self.memoria.ajustar(ctx.guild.id, registro_canal="0")
            texto = "Registro desligado."
        else:
            await self.memoria.ajustar(ctx.guild.id, registro_canal=str(canal.id))
            texto = f"Vou registrar tudo em {canal.mention}. Confira quem vê esse canal: aparecem mensagens apagadas e punições."
            if not ctx.guild.me.guild_permissions.view_audit_log:
                texto += "\nMe falta **Ver registro de auditoria**: sem ela, não vejo banimentos, castigos nem mudanças de cargo."
        self.canais.pop(ctx.guild.id, None)
        await responder(ctx, texto)
