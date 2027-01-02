"""Valores em centavos, para a conta nunca errar por arredondamento."""

import re

MAXIMO = 100_000_00


def ler_reais(texto: str) -> int | None:
    """"R$ 1.234,50", "1234.5" ou "20" em centavos. None se não for um valor."""
    limpo = re.sub(r"[R$\s]", "", texto, flags=re.IGNORECASE)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", limpo):
        limpo = limpo.replace(".", "")
    limpo = limpo.replace(",", ".")
    if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", limpo):
        return None
    inteiro, _, centavos = limpo.partition(".")
    valor = int(inteiro) * 100 + int(centavos.ljust(2, "0") or 0)
    return valor if valor <= MAXIMO else None


def reais(centavos: int) -> str:
    return f"R$ {centavos / 100:,.2f}".translate(str.maketrans(",.", ".,"))


def com_desconto(centavos: int, percentual: int) -> int:
    return centavos - (centavos * percentual + 50) // 100


def para_api(centavos: int) -> str:
    """O formato que os bancos usam: "19.00"."""
    return f"{centavos // 100}.{centavos % 100:02}"


def de_api(texto: str) -> int:
    achado = re.fullmatch(r"(\d{1,10})\.(\d{2})", texto)
    if achado is None:
        raise ValueError("valor fora do padrão do Pix")
    return int(achado[1]) * 100 + int(achado[2])
