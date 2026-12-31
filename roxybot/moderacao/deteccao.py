"""Reconhece spam, golpe e raid. Só texto e janelas de tempo: nenhuma chamada ao Discord aqui."""

import re
from collections import defaultdict, deque
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import urlsplit

# Limites folgados de propósito: conversa animada não pode parecer spam.
FLOOD = (11, 12)  # mensagens em segundos
REPETIDA = (5, 20)
ESPALHADA = (3, 45)  # canais diferentes em segundos
MENCOES = 8  # pessoas em uma única mensagem
ENTRADAS = (25, 60)
ENTRADAS_NOVAS = (5, 120)
CONTA_NOVA_DIAS = 7
# "kkkk" e "oi" repetidos são conversa; só textos maiores, links e anexos contam como repetição.
MINIMO_REPETIDA = 12

CONVITE = re.compile(r"(?:discord(?:app)?\.com/invite|discord\.gg)/([\w-]{2,40})", re.IGNORECASE)
LINK = re.compile(r"https?://[^\s<>()\[\]]+", re.IGNORECASE)
LINK_DISFARCADO = re.compile(r"\[([^\]\n]{4,200})\]\(<?(https?://[^\s)>]+)>?\)", re.IGNORECASE)
ISCA = re.compile(
    r"(?:free|gr[aá]tis|de gra[cç]a|gift|presente)\W+(?:\w+\W+){0,3}(?:nitro|robux)"
    r"|(?:nitro|robux)\W+(?:\w+\W+){0,3}(?:free|gr[aá]tis|de gra[cç]a|gift)",
    re.IGNORECASE,
)
OFICIAIS = {
    "discord.com", "discord.gg", "discordapp.com", "discordapp.net", "discord.media", "discord.new", "discord.gift",
    "discordstatus.com", "steamcommunity.com", "steampowered.com", "roblox.com", "rbxcdn.com",
}
# Links comuns em conversa de jogo: "robux grátis" com vídeo do YouTube não é caso de apagar.
COMUNS = {"youtube.com", "youtu.be", "twitch.tv", "instagram.com", "tiktok.com", "x.com", "google.com", "epicgames.com"}
IMITADOS = ("discord", "discordapp", "steamcommunity", "steampowered", "roblox")


@dataclass(frozen=True, slots=True)
class Abuso:
    tipo: str
    motivo: str
    # (canal, mensagem) de tudo que faz parte, para apagar junto.
    mensagens: tuple[tuple[int, int], ...]


def link_de_golpe(texto: str) -> str | None:
    """Motivo, quando a mensagem traz um link que tenta enganar."""
    for rotulo, destino in LINK_DISFARCADO.findall(texto):
        mostrado = re.search(r"([\w-]+\.)+[a-z]{2,}", rotulo.lower())
        if mostrado and _dominio(f"https://{mostrado[0]}") != _dominio(destino):
            return f"escondeu o endereço {_dominio(destino)} atrás de {mostrado[0]}"
    dominios = [_dominio(link) for link in LINK.findall(texto)]
    for dominio in dominios:
        if original := _imitacao(dominio):
            return f"mandou link que imita o site oficial ({dominio} se passando por {original})"
    if ISCA.search(texto) and any(dominio not in OFICIAIS | COMUNS for dominio in dominios):
        return "ofereceu Nitro ou Robux de graça com link suspeito"
    return None


def _dominio(link: str) -> str:
    try:
        host = (urlsplit(link).hostname or "").removeprefix("www.")
    except ValueError:
        return ""
    return ".".join(host.split(".")[-2:])


def _imitacao(dominio: str) -> str | None:
    if dominio in OFICIAIS or "." not in dominio:
        return None
    nome = dominio.split(".")[0]
    # Troca letras que o olho confunde: d1sc0rd, disc0rd, dlscord.
    claro = nome.translate(str.maketrans("013457", "oleast")).replace("rn", "m")
    for original in IMITADOS:
        if nome == original:
            return None  # discord.me e parecidos são sites comuns com outro final.
        parecido = SequenceMatcher(None, claro, original).ratio() >= 0.85 and abs(len(claro) - len(original)) <= 1
        # "discords" é um site de verdade; imitação troca, engole ou inverte letras.
        if parecido and not nome.startswith(original):
            return original
    return None


def assinatura(texto: str, anexos=()) -> str:
    """Para comparar repetições. Vazia quando a mensagem é curta demais para contar."""
    # Espaços, caixa e letras esticadas não disfarçam uma cópia.
    limpo = re.sub(r"(.)\1{2,}", r"\1", re.sub(r"\s+", " ", texto).strip().casefold())
    arquivos = ",".join(sorted(f"{nome}:{tamanho}" for nome, tamanho in anexos))
    if len(limpo) < MINIMO_REPETIDA and not arquivos and not LINK.search(limpo):
        return ""
    return f"{limpo}|{arquivos}"


class VigiaMensagens:
    """Mensagens recentes de cada pessoa em um servidor."""

    def __init__(self) -> None:
        self.pessoas: dict[int, deque] = defaultdict(lambda: deque(maxlen=30))

    def conferir(
        self, agora: float, pessoa: int, canal: int, mensagem: int, texto: str, anexos=(), mencoes: int = 0
    ) -> Abuso | None:
        chave = assinatura(texto, anexos)
        recentes = self.pessoas[pessoa]
        recentes.append((agora, canal, mensagem, chave))

        def ids(itens) -> tuple[tuple[int, int], ...]:
            return tuple((item[1], item[2]) for item in itens)

        if motivo := link_de_golpe(texto):
            return Abuso("golpe", motivo, ((canal, mensagem),))
        if mencoes >= MENCOES:
            return Abuso("mencoes", f"mencionou {mencoes} pessoas em uma mensagem", ((canal, mensagem),))
        if chave:
            iguais = [item for item in recentes if item[3] == chave and agora - item[0] <= ESPALHADA[1]]
            canais = len({item[1] for item in iguais})
            if canais >= ESPALHADA[0]:
                return Abuso("espalhada", f"mandou a mesma mensagem em {canais} canais", ids(iguais))
            seguidas = [item for item in iguais if agora - item[0] <= REPETIDA[1]]
            if len(seguidas) >= REPETIDA[0]:
                return Abuso("repetida", f"repetiu a mesma mensagem {len(seguidas)} vezes", ids(seguidas))
        rajada = [item for item in recentes if agora - item[0] <= FLOOD[1]]
        if len(rajada) >= FLOOD[0]:
            return Abuso("flood", f"mandou {len(rajada)} mensagens em {FLOOD[1]} segundos", ids(rajada))
        return None

    def esquecer(self, pessoa: int) -> None:
        self.pessoas.pop(pessoa, None)

    def limpar(self, agora: float) -> None:
        """Sem isto, cada pessoa nova ocuparia memória para sempre."""
        for pessoa in [p for p, itens in self.pessoas.items() if agora - itens[-1][0] > 120]:
            del self.pessoas[pessoa]


class VigiaEntradas:
    """Entradas recentes em um servidor."""

    def __init__(self) -> None:
        self.entradas: deque[tuple[float, int, bool]] = deque(maxlen=500)

    def registrar(self, agora: float, pessoa: int, dias_de_conta: float) -> str | None:
        """Devolve o motivo quando o ritmo parece raid."""
        self.entradas.append((agora, pessoa, dias_de_conta < CONTA_NOVA_DIAS))
        while agora - self.entradas[0][0] > max(ENTRADAS[1], ENTRADAS_NOVAS[1]):
            self.entradas.popleft()
        total = len({pessoa for quando, pessoa, _ in self.entradas if agora - quando <= ENTRADAS[1]})
        novas = len({pessoa for quando, pessoa, nova in self.entradas if nova and agora - quando <= ENTRADAS_NOVAS[1]})
        if novas >= ENTRADAS_NOVAS[0]:
            return f"{novas} contas com menos de {CONTA_NOVA_DIAS} dias entraram em {ENTRADAS_NOVAS[1] // 60} minutos"
        if total >= ENTRADAS[0]:
            return f"{total} pessoas entraram em {ENTRADAS[1]} segundos"
        return None
