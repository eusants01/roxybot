"""QR Code do Pix, a partir do copia e cola que o banco devolve."""

import io

import segno


def qrcode(codigo: str) -> io.BytesIO:
    imagem = io.BytesIO()
    # Borda branca de 4 módulos: sem ela, muitos bancos não leem no tema escuro.
    segno.make(codigo, error="m", micro=False).save(imagem, kind="png", scale=10, border=4)
    imagem.seek(0)
    return imagem
