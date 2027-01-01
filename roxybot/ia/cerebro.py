"""Conversa com a OpenAI: escolha do modelo, cache, ferramentas, custo e recuperação de falhas."""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)

from .memoria import Gasto

log = logging.getLogger(__name__)

# Dia a dia, perguntas difíceis e resumos em segundo plano.
MODELO = "gpt-6.2-sol"
MODELO_FORTE = "gpt-6.3-astra"
MODELO_LEVE = "gpt-6-luna"

# Dólares por 1 milhão de tokens: entrada, entrada em cache, saída.
# Conferido em 31/12/2026 em https://developers.openai.com/api/docs/pricing
PRECOS = {
    "gpt-6.3-astra": (8.00, 0.40, 40.00),
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
}
PRECO_BUSCA = 0.01
# Gravar no cache custa 25% a mais que a entrada comum.
EXTRA_GRAVACAO = 0.25

MAX_RODADAS = 5
MAX_SAIDA = 1800
# O teto da OpenAI soma o raciocínio; sem esta folga, a resposta sai cortada.
FOLGA_RACIOCINIO = {"low": 4000, "medium": 10000}
TEMPO_LIMITE = {"low": 60, "medium": 120}

Executar = Callable[[str, dict], Awaitable[str]]


class PrecisaPensar(Exception):
    """O modelo do dia a dia pediu ajuda do modelo forte."""


@dataclass(slots=True)
class Resposta:
    texto: str
    modelo: str
    cortada: bool = False
    fontes: list[str] = field(default_factory=list)


class Cerebro:
    def __init__(self, chave: str) -> None:
        self.cliente = AsyncOpenAI(api_key=chave, max_retries=2) if chave else None
        self.indisponiveis: set[str] = set()
        self.ultimo_erro = ""

    async def fechar(self) -> None:
        if self.cliente is not None:
            await self.cliente.close()

    async def conversar(
        self, *, fixo: str, entrada: list, ferramentas: list[dict], executar: Executar, forte: bool, economizar: bool,
        gasto: Gasto, usuario: str,
    ) -> Resposta:
        """Responde usando as ferramentas que precisar. `gasto` recebe o consumo mesmo se algo falhar."""
        base = [_bloco_fixo(fixo), *entrada]
        modelo = MODELO_FORTE if forte and not economizar else MODELO
        extras = [] if modelo == MODELO_FORTE or economizar else [PENSAR_MELHOR]
        try:
            esforco = "medium" if forte else "low"
            return await self._rodadas(modelo, esforco, base, [*ferramentas, *extras], executar, gasto, usuario)
        except PrecisaPensar:
            return await self._rodadas(MODELO_FORTE, "medium", base, ferramentas, executar, gasto, usuario)

    async def _rodadas(
        self, modelo: str, esforco: str, base: list, ferramentas: list[dict], executar: Executar, gasto: Gasto, usuario: str
    ) -> Resposta:
        entrada = list(base)
        for rodada in range(MAX_RODADAS):
            resposta, usado = await self._pedir(
                modelo,
                gasto,
                input=entrada,
                tools=ferramentas,
                tool_choice="none" if rodada == MAX_RODADAS - 1 else "auto",
                reasoning={"effort": esforco},
                include=["reasoning.encrypted_content"],
                max_output_tokens=MAX_SAIDA + FOLGA_RACIOCINIO[esforco],
                prompt_cache_key=f"roxy-{modelo}",
                prompt_cache_options={"mode": "explicit", "ttl": "30m"},
                safety_identifier=usuario,
                timeout=TEMPO_LIMITE[esforco],
            )
            chamadas = [item for item in resposta.output if item.type == "function_call"]
            if not chamadas:
                return Resposta(
                    texto=resposta.output_text or "",
                    modelo=usado,
                    cortada=resposta.status == "incomplete",
                    fontes=_fontes(resposta),
                )
            if any(chamada.name == "pensar_melhor" for chamada in chamadas):
                raise PrecisaPensar
            entrada += resposta.output
            for chamada in chamadas:
                entrada.append(
                    {
                        "type": "function_call_output",
                        "call_id": chamada.call_id,
                        "output": await executar(chamada.name, _argumentos(chamada.arguments)),
                    }
                )
        raise RuntimeError("a OpenAI continuou pedindo ferramentas depois do limite")

    async def extrair(
        self, instrucoes: str, texto: str | list, nome: str, esquema: dict, gasto: Gasto, modelo: str = MODELO_LEVE
    ) -> dict:
        """Trabalho em segundo plano com resposta em JSON."""
        resposta, _ = await self._pedir(
            modelo,
            gasto,
            instructions=instrucoes,
            input=texto,
            reasoning={"effort": "low"},
            max_output_tokens=6000,
            text={"format": {"type": "json_schema", "name": nome, "strict": True, "schema": esquema}},
            timeout=90,
        )
        return json.loads(resposta.output_text)

    async def _pedir(self, modelo: str, gasto: Gasto, **opcoes):
        """Uma chamada. Troca de modelo se a chave não tiver acesso e tira imagens que a OpenAI recusar."""
        if self.cliente is None:
            raise RuntimeError("OPENAI_API_KEY ausente")
        candidatos = [m for m in dict.fromkeys((modelo, MODELO, MODELO_FORTE, MODELO_LEVE)) if m not in self.indisponiveis]
        for candidato in candidatos or [modelo]:
            try:
                resposta = await self.cliente.responses.create(model=candidato, store=False, **opcoes)
            except (NotFoundError, PermissionDeniedError):
                log.warning("A chave não tem acesso ao modelo %s; tentando outro.", candidato)
                self.indisponiveis.add(candidato)
                continue
            except BadRequestError as erro:
                if "image" not in str(erro).lower() or not _tem_imagem(opcoes["input"]):
                    raise
                log.warning("A OpenAI recusou uma imagem; repetindo sem ela.")
                opcoes["input"] = _sem_imagens(opcoes["input"])
                resposta = await self.cliente.responses.create(model=candidato, store=False, **opcoes)
            _somar(gasto, candidato, resposta)
            self.ultimo_erro = ""
            return resposta, candidato
        raise PermissionError("nenhum modelo está liberado para esta chave")

    def explicar(self, erro: Exception) -> str:
        """Motivo em português, sem o texto da OpenAI, que pode trazer parte da chave."""
        codigo = getattr(erro, "code", None) or ""
        if isinstance(erro, AuthenticationError):
            motivo = "a chave da OpenAI é inválida ou foi revogada"
        elif codigo == "insufficient_quota":
            motivo = "a conta da OpenAI está sem saldo"
        elif isinstance(erro, RateLimitError):
            motivo = "a OpenAI pediu para esperar (limite de velocidade)"
        elif isinstance(erro, PermissionError):
            motivo = "a chave não tem acesso aos modelos da Roxy"
        elif isinstance(erro, APIConnectionError):
            motivo = "não consegui conexão com a OpenAI"
        elif isinstance(erro, APIStatusError):
            motivo = f"a OpenAI respondeu com erro {erro.status_code} {codigo}".strip()
        elif isinstance(erro, APIError):
            motivo = "a OpenAI falhou no meio da resposta"
        else:
            motivo = f"erro interno ({type(erro).__name__})"
        self.ultimo_erro = motivo
        return motivo


PENSAR_MELHOR = {
    "type": "function",
    "name": "pensar_melhor",
    "description": "Passa a pergunta para o seu raciocínio mais forte. Use, sem escrever nada antes, em cálculo, lógica, "
    "código ou análise que você não resolve com segurança. Nunca em papo casual.",
    "strict": True,
    "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
}


def _bloco_fixo(texto: str) -> dict:
    """Parte igual em toda conversa, marcada para a OpenAI guardar em cache."""
    bloco = {"type": "input_text", "text": texto, "prompt_cache_breakpoint": {"mode": "explicit"}}
    return {"role": "developer", "content": [bloco]}


def _argumentos(texto: str) -> dict:
    try:
        dados = json.loads(texto or "{}")
    except json.JSONDecodeError:
        return {}
    return dados if isinstance(dados, dict) else {}


def _tem_imagem(entrada) -> bool:
    return any(
        isinstance(item, dict)
        and isinstance(item.get("content"), list)
        and any(parte.get("type") == "input_image" for parte in item["content"])
        for item in entrada
    )


def _sem_imagens(entrada: list) -> list:
    nova = []
    for item in entrada:
        if isinstance(item, dict) and isinstance(item.get("content"), list):
            partes = [parte for parte in item["content"] if parte.get("type") != "input_image"]
            if len(partes) < len(item["content"]):
                partes.append({"type": "input_text", "text": "[Uma imagem não abriu. Se importar, peça de novo.]"})
            item = {**item, "content": partes}
        nova.append(item)
    return nova


def _fontes(resposta) -> list[str]:
    """Páginas citadas pela busca na web, sem repetir."""
    urls = {}
    for item in resposta.output:
        for parte in getattr(item, "content", None) or ():
            for nota in getattr(parte, "annotations", None) or ():
                if getattr(nota, "type", "") == "url_citation":
                    urls.setdefault(nota.url.split("?utm_source")[0], None)
    return list(urls)


def _somar(gasto: Gasto, modelo: str, resposta) -> None:
    uso = resposta.usage
    if uso is None:
        return
    detalhes = uso.input_tokens_details
    cache = getattr(detalhes, "cached_tokens", 0) or 0
    gravados = getattr(detalhes, "cache_write_tokens", 0) or 0
    buscas = sum(item.type == "web_search_call" for item in resposta.output)
    entrada_preco, cache_preco, saida_preco = PRECOS[modelo]
    gasto.entrada += uso.input_tokens
    gasto.cache += cache
    gasto.saida += uso.output_tokens
    gasto.buscas += buscas
    gasto.custo += (
        (uso.input_tokens - cache + gravados * EXTRA_GRAVACAO) * entrada_preco
        + cache * cache_preco
        + uso.output_tokens * saida_preco
    ) / 1_000_000 + buscas * PRECO_BUSCA
