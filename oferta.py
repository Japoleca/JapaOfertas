"""Modelo de uma oferta e formatação da mensagem no estilo dos grupos de promo."""

from dataclasses import dataclass
from html import escape

from config import CATEGORIAS, EMOJI_PRECO

LIMITE_LEGENDA = 1024  # limite do Telegram para legenda de foto


def reais(valor: float) -> str:
    """76 -> 'R$76' | 76.9 -> 'R$76,90'"""
    if float(valor).is_integer():
        return f"R${int(valor)}"
    return f"R${valor:.2f}".replace(".", ",")


@dataclass
class Oferta:
    categoria: str         # uma das chaves de CATEGORIAS (define o emoji do título)
    titulo: str            # chamada em destaque, ex.: "PEITA DA MASH"
    produto: str           # nome do produto
    preco_por: float
    link: str
    preco_de: float | None = None
    subtitulo: str = ""    # frase curta, ex.: "38 conto cada"
    cupom: str = ""        # ex.: "resgate o cupom de R$15 OFF"
    foto: str = ""         # file_id do Telegram ou URL da imagem
    prioridade: bool = False
    id: int | None = None

    @property
    def emoji(self) -> str:
        return CATEGORIAS.get(self.categoria, CATEGORIAS["outros"])

    def mensagem(self) -> str:
        linhas = [f"{self.emoji} <b>{escape(self.titulo.upper())}</b>"]
        if self.subtitulo:
            linhas.append(escape(self.subtitulo))
        linhas.append("")
        linhas.append(escape(self.produto))
        linhas.append("")

        if self.preco_de:
            linhas.append(
                f"De: <s>{reais(self.preco_de)}</s> | "
                f"Por: <b>{reais(self.preco_por)}</b> {EMOJI_PRECO}"
            )
        else:
            linhas.append(f"Por: <b>{reais(self.preco_por)}</b> {EMOJI_PRECO}")

        if self.cupom:
            linhas.append(f"⚠️ <b>{escape(self.cupom)}</b>")

        linhas.append("")
        linhas.append(f"Link: {escape(self.link)}")
        return "\n".join(linhas)
