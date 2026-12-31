"""Medidas de moderação: pedidos com confirmação, botões dos alertas e fichas."""

import logging
import time
from datetime import timedelta

import discord
from discord.ext import commands

from ..database import Database
from ..equipe import CANAL_GERENCIA_ID, CHEFES, exigir_gerencia
from ..moderacao.cartoes import BotaoModeracao, cartao_caso
from ..moderacao.casos import (
    APLICADO,
    DECIDINDO,
    FALHOU,
    MAX_CASTIGO,
    MEDIDAS,
    RECUSADO,
    VALIDADE_PEDIDO,
    Casos,
    resumo,
)
from ..utils.componentes import criar_aviso, responder
from ..utils.envio import buscar_canal
from ..utils.texto import nome_limpo

log = logging.getLogger(__name__)
CASTIGO_DO_ALERTA = 60  # minutos


class Moderacao(commands.Cog):
    """Nada aqui pune sozinho: toda medida tem uma pessoa que decidiu."""

    def __init__(self, bot: commands.Bot, database: Database) -> None:
        self.bot = bot
        self.casos = Casos(database)

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(BotaoModeracao)

    async def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(BotaoModeracao)

    async def cog_check(self, ctx: commands.Context) -> bool:
        return exigir_gerencia(ctx)

    # Pedidos ---------------------------------------------------------------------
    async def pedir(
        self, servidor: discord.Guild, quem: discord.Member, alvo: discord.Member | discord.User, medida: str,
        motivo: str, minutos: int,
    ) -> str:
        """Abre o pedido na gerência. Devolve o que aconteceu, para a Roxy contar."""
        motivo = " ".join(motivo.split())
        if not motivo:
            return "Faltou o motivo. Pergunte à pessoa."
        if medida == "castigar" and not 1 <= minutos <= MAX_CASTIGO:
            return "Recusado: o castigo precisa ter de 1 minuto a 28 dias. Se faltou a duração, pergunte."
        if erro := self.impedimento(servidor, quem, alvo, medida):
            return f"Recusado: {erro}"
        canal = await buscar_canal(servidor, CANAL_GERENCIA_ID)
        if canal is None:
            return "Falhou: não consegui abrir o canal da gerência."
        caso = await self.casos.abrir(
            servidor=servidor.id, alvo=alvo.id, nome=alvo.name, medida=medida, motivo=motivo,
            minutos=minutos if medida == "castigar" else 0, pedido_por=quem.id,
        )
        chefes = [] if quem.id in CHEFES else [discord.Object(id_) for id_ in CHEFES]
        view = cartao_caso(caso)
        if chefes:
            view.add_item(discord.ui.TextDisplay(" ".join(f"<@{chefe.id}>" for chefe in chefes)))
        await canal.send(
            view=view, allowed_mentions=discord.AllowedMentions(users=chefes or False, roles=False, everyone=False)
        )
        return f"Pedido #{caso.id} aberto com botões. Nada foi aplicado ainda: falta Sants ou Queiroz confirmar."

    def impedimento(
        self, servidor: discord.Guild, quem: discord.Member, alvo: discord.Member | discord.User, medida: str
    ) -> str | None:
        """Por que a medida não pode ser aplicada, ou None se estiver tudo certo."""
        permissao = MEDIDAS[medida].permissao
        if not getattr(servidor.me.guild_permissions, permissao) and medida != "advertir":
            return f"me falta a permissão {NOMES_PERMISSOES[permissao]} no servidor."
        if medida in ("liberar", "desbanir"):
            return None
        if alvo.id == servidor.me.id:
            return "não vou me punir."
        if alvo.id in CHEFES or alvo.id == servidor.owner_id:
            return "essa pessoa é chefe do servidor."
        if not isinstance(alvo, discord.Member):
            return None if medida == "banir" else "essa pessoa não está no servidor."
        if quem.id not in CHEFES and alvo.top_role >= quem.top_role:
            return "quem pediu não tem cargo acima dessa pessoa."
        if medida == "advertir":
            return None
        if alvo.top_role >= servidor.me.top_role:
            return "o meu cargo precisa ficar acima do cargo dessa pessoa."
        if medida == "castigar" and alvo.guild_permissions.administrator:
            return "o Discord não permite castigar administradores."
        return None

    async def aplicar(
        self, servidor: discord.Guild, alvo_id: int, medida: str, *, motivo: str, minutos: int, registro: str
    ) -> tuple[bool, str]:
        """Executa no Discord. Devolve (deu certo, detalhe)."""
        alvo = servidor.get_member(alvo_id)
        try:
            if medida == "banir":
                await servidor.ban(discord.Object(alvo_id), reason=registro, delete_message_seconds=0)
                return True, ""
            if medida == "desbanir":
                await servidor.unban(discord.Object(alvo_id), reason=registro)
                return True, ""
            if alvo is None:
                return False, "A pessoa não está mais no servidor."
            if medida == "castigar":
                await alvo.timeout(timedelta(minutes=minutos), reason=registro)
            elif medida == "liberar":
                await alvo.timeout(None, reason=registro)
            elif medida == "expulsar":
                await alvo.kick(reason=registro)
        except discord.NotFound:
            return False, "O Discord não encontrou essa pessoa ou esse banimento."
        except discord.Forbidden:
            return False, "O Discord recusou: confira minhas permissões e se o meu cargo está acima do dela."
        except discord.HTTPException as erro:
            log.exception("Falha ao aplicar %s em %s", medida, alvo_id)
            return False, f"O Discord respondeu com erro {erro.status}. Tente de novo."
        if medida not in ("advertir", "castigar"):
            return True, ""
        avisada = await self._avisar(alvo, medida, motivo, minutos)
        return True, "A pessoa foi avisada por DM." if avisada else "A pessoa está com a DM fechada e não recebeu o aviso."

    @staticmethod
    async def _avisar(alvo: discord.Member, medida: str, motivo: str, minutos: int) -> bool:
        """Aviso formal por DM. Aqui a Roxy não brinca."""
        if medida == "castigar":
            fim = int(time.time()) + minutos * 60
            texto = f"Você está em castigo no **{alvo.guild.name}** até <t:{fim}:f>."
        else:
            texto = f"Você recebeu uma advertência no **{alvo.guild.name}**."
        texto += f"\n**Motivo:** {motivo}\n\nSe achar que houve engano, fale com a equipe do servidor."
        try:
            await alvo.send(view=criar_aviso(texto, titulo=MEDIDAS[medida].nome))
        except discord.HTTPException:
            return False
        return True

    # Botões ----------------------------------------------------------------------
    async def apertou(self, interaction: discord.Interaction, acao: str, alvo: int) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        if acao in ("confirmar", "recusar"):
            await self._decidir(interaction, alvo, acao == "confirmar")
        elif acao in ("castigar", "banir", "engano"):
            await self._resolver_alerta(interaction, acao, alvo)
        else:
            await self._convites(interaction, pausar=acao == "pausar")

    async def _decidir(self, interaction: discord.Interaction, id_: int, confirmar: bool) -> None:
        servidor, quem = interaction.guild, interaction.user
        if quem.id not in CHEFES:
            await _so_para_quem_clicou(interaction, "Só o **Sants** ou o **Queiroz** decidem pedidos.")
            return
        await interaction.response.defer()
        caso = await self.casos.buscar(id_)
        if caso is None or caso.guild_id != servidor.id or not await self.casos.assumir(id_, quem.id):
            await _so_para_quem_clicou(interaction, "Esse pedido já foi decidido.")
            return
        caso.decidido_por, caso.situacao, detalhe = quem.id, RECUSADO, ""
        if confirmar and caso.criado_em < time.time() - VALIDADE_PEDIDO:
            detalhe = "O pedido tinha mais de 7 dias e venceu. Peça de novo se ainda fizer sentido."
        elif confirmar:
            certo, detalhe = await self.aplicar(
                servidor, caso.user_id, caso.medida, motivo=caso.motivo, minutos=caso.minutos,
                registro=f"Caso #{caso.id}, confirmado por {quem.name}: {caso.motivo}"[:500],
            )
            caso.situacao = APLICADO if certo else FALHOU
        await self.casos.concluir(id_, caso.situacao)
        await interaction.edit_original_response(
            view=cartao_caso(caso, detalhe=detalhe), allowed_mentions=discord.AllowedMentions.none()
        )

    async def _resolver_alerta(self, interaction: discord.Interaction, acao: str, alvo_id: int) -> None:
        """Botões do alerta de spam: valem para quem já teria essa permissão no Discord."""
        servidor, quem = interaction.guild, interaction.user
        medida = "liberar" if acao == "engano" else acao
        if quem.id not in CHEFES and not getattr(quem.guild_permissions, MEDIDAS[medida].permissao):
            falta = NOMES_PERMISSOES[MEDIDAS[medida].permissao]
            await _so_para_quem_clicou(interaction, f"Você precisa da permissão **{falta}** para isso.")
            return
        alvo = servidor.get_member(alvo_id) or discord.Object(alvo_id)
        if acao != "engano":
            if erro := self.impedimento(servidor, quem, alvo, medida):
                await _so_para_quem_clicou(interaction, f"Não dá: {erro}")
                return
        await interaction.response.defer()
        nome = getattr(alvo, "name", str(alvo_id))
        if acao == "engano":
            if isinstance(alvo, discord.Member) and alvo.is_timed_out():
                await self.aplicar(
                    servidor, alvo_id, "liberar", motivo="", minutos=0, registro=f"Engano, liberado por {quem.name}"
                )
            fim = f"🕊️ <@{quem.id}> marcou como engano."
        else:
            motivo = "Spam ou golpe detectado pela proteção"
            certo, detalhe = await self.aplicar(
                servidor, alvo_id, medida, motivo=motivo, minutos=CASTIGO_DO_ALERTA,
                registro=f"Alerta da proteção, decidido por {quem.name}",
            )
            caso = await self.casos.abrir(
                servidor=servidor.id, alvo=alvo_id, nome=nome, medida=medida, motivo=motivo,
                minutos=CASTIGO_DO_ALERTA if medida == "castigar" else 0, pedido_por=quem.id, situacao=DECIDINDO,
            )
            await self.casos.concluir(caso.id, APLICADO if certo else FALHOU)
            feito = MEDIDAS[medida].nome + (" aplicado" if certo else " não deu certo")
            fim = f"{MEDIDAS[medida].icone} {feito}, por <@{quem.id}> (caso #{caso.id}). {detalhe}"
        await _encerrar_alerta(interaction, fim)

    async def _convites(self, interaction: discord.Interaction, *, pausar: bool) -> None:
        quem = interaction.user
        if quem.id not in CHEFES and not quem.guild_permissions.manage_guild:
            await _so_para_quem_clicou(interaction, "Você precisa da permissão **Gerenciar Servidor** para isso.")
            return
        await interaction.response.defer()
        ate = discord.utils.utcnow() + timedelta(hours=1) if pausar else None
        try:
            await interaction.guild.edit(invites_disabled_until=ate, reason=f"Raid: decidido por {quem.name}")
        except discord.HTTPException:
            await _so_para_quem_clicou(interaction, "O Discord recusou. Preciso da permissão **Gerenciar Servidor**.")
            return
        fim = f"⛔ Convites pausados até <t:{int(ate.timestamp())}:t>" if pausar else "✅ Convites liberados"
        await _encerrar_alerta(interaction, f"{fim}, por <@{quem.id}>.", (BotaoModeracao("retomar"),) if pausar else ())

    # Comandos --------------------------------------------------------------------
    @commands.command(name="ficha")
    async def ficha(self, ctx: commands.Context, pessoa: discord.User) -> None:
        """Conta, cargos e histórico de medidas de alguém, mesmo fora do servidor."""
        await responder(ctx, await self.texto_ficha(ctx.guild, pessoa), titulo=f"Ficha: {nome_limpo(pessoa)}")

    async def texto_ficha(self, servidor: discord.Guild, pessoa: discord.Member | discord.User) -> str:
        membro = servidor.get_member(pessoa.id)
        linhas = [f"**Conta:** `{pessoa.name}`, `{pessoa.id}`, criada em <t:{int(pessoa.created_at.timestamp())}:D>"]
        if membro is None:
            linhas.append("**No servidor:** não está")
        else:
            if membro.joined_at:
                linhas.append(f"**No servidor:** desde <t:{int(membro.joined_at.timestamp())}:D>")
            if membro.is_timed_out():
                linhas.append(f"**Em castigo:** até <t:{int(membro.timed_out_until.timestamp())}:f>")
            cargos = [cargo.mention for cargo in reversed(membro.roles) if not cargo.is_default()]
            linhas.append(f"**Cargos:** {' '.join(cargos[:15]) or 'nenhum'}")
        casos = await self.casos.historico(servidor.id, pessoa.id)
        linhas.append("\n**Histórico**\n" + ("\n".join(resumo(caso) for caso in casos) or "Ficha limpa."))
        return "\n".join(linhas)[:3800]

    @commands.command(name="pedidos")
    async def pedidos(self, ctx: commands.Context) -> None:
        """Pedidos que ainda esperam uma decisão."""
        await responder(ctx, await self.texto_pendentes(ctx.guild), titulo="Pedidos em aberto")

    async def texto_pendentes(self, servidor: discord.Guild) -> str:
        casos = await self.casos.pendentes(servidor.id)
        return "\n".join(f"{resumo(caso)} (<@{caso.user_id}>)" for caso in casos)[:3800] or "Nenhum. Mesa limpa."


NOMES_PERMISSOES = {
    "moderate_members": "Castigar membros",
    "kick_members": "Expulsar membros",
    "ban_members": "Banir membros",
}


async def _so_para_quem_clicou(interaction: discord.Interaction, texto: str) -> None:
    enviar = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await enviar(view=criar_aviso(texto), ephemeral=True)


async def _encerrar_alerta(
    interaction: discord.Interaction, fim: str, botoes: tuple[BotaoModeracao, ...] = ()
) -> None:
    """Mantém o texto do alerta e troca os botões pelo resultado."""
    view = discord.ui.LayoutView.from_message(interaction.message, timeout=None)
    cartao = next(item for item in view.children if isinstance(item, discord.ui.Container))
    for item in list(cartao.children):
        if isinstance(item, discord.ui.ActionRow):
            cartao.remove_item(item)
    cartao.add_item(discord.ui.TextDisplay(fim))
    if botoes:
        cartao.add_item(discord.ui.ActionRow(*botoes))
    await interaction.edit_original_response(view=view, allowed_mentions=discord.AllowedMentions.none())
