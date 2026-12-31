"""Conexão de voz e status rotativo da Roxy no Connect Club."""

import logging
from itertools import cycle

import discord
from discord.ext import commands, tasks

log = logging.getLogger(__name__)

CANAL_VOZ_ID = 1588289940846940270
INTERVALO_VOZ = 30  # segundos
INTERVALO_STATUS = 60  # segundos
FRASES = (
    "<a:emoji_1432:1588288343521763451> Boas-vindas ao Connect Club!",
    "🎧 Bora de call?",
    "🎁 Já conferiu os sorteios?",
    "🎮 Quem topa mais uma partida?",
    "📅 De olho nos próximos eventos!",
)


class Presenca(commands.Cog):
    """As duas tarefas são independentes e iniciam uma única vez por cog."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._frases = cycle(FRASES)
        self._reconectando: discord.VoiceProtocol | None = None
        self._aviso_voz: str | None = None

    async def cog_load(self) -> None:
        self.manter_voz.start()
        self.alternar_status.start()

    def cog_unload(self) -> None:
        self.manter_voz.cancel()
        self.alternar_status.cancel()

    @tasks.loop(seconds=INTERVALO_STATUS)
    async def alternar_status(self) -> None:
        if not self.bot.is_ready():
            return
        try:
            await self.bot.change_presence(
                status=discord.Status.online,
                activity=discord.CustomActivity(name=next(self._frases)),
            )
        except Exception:
            log.exception("Falha ao atualizar o status. Vou tentar na próxima rotação.")

    def _avisar(self, motivo: str) -> None:
        if motivo != self._aviso_voz:
            log.warning("Call %s: %s", CANAL_VOZ_ID, motivo)
            self._aviso_voz = motivo

    @tasks.loop(seconds=INTERVALO_VOZ)
    async def manter_voz(self) -> None:
        if not self.bot.is_ready():
            return
        canal = self.bot.get_channel(CANAL_VOZ_ID)
        if not isinstance(canal, discord.VoiceChannel):
            self._avisar("canal de voz indisponível. Confira o ID e o acesso da Roxy.")
            return
        if canal.guild.unavailable or canal.guild.me is None:
            return
        permissoes = canal.permissions_for(canal.guild.me)
        if not (permissoes.view_channel and permissoes.connect):
            self._avisar("faltam as permissões Ver canal e/ou Conectar.")
            return
        self._aviso_voz = None
        try:
            await self._garantir_conexao(canal)
        except Exception:
            log.exception("Falha na call %s. A próxima verificação tentará de novo.", canal.id)

    async def _garantir_conexao(self, canal: discord.VoiceChannel) -> None:
        voz = canal.guild.voice_client
        if voz is not None and voz.is_connected():
            self._reconectando = None
            if voz.channel.id != canal.id:
                await voz.move_to(canal, timeout=20)
                # Ao mover, o Discord pode redefinir o estado de áudio.
                await canal.guild.change_voice_state(channel=canal, self_mute=True, self_deaf=True)
            return

        if voz is not None:
            # Dê um ciclo à reconexão automática antes de substituir uma sessão travada.
            if self._reconectando is not voz:
                self._reconectando = voz
                return
            await voz.disconnect(force=True)

        self._reconectando = None
        await canal.connect(timeout=20, reconnect=True, self_mute=True, self_deaf=True)
        log.info("Roxy conectada à call %s.", canal.id)

    @manter_voz.before_loop
    @alternar_status.before_loop
    async def aguardar_discord(self) -> None:
        await self.bot.wait_until_ready()
