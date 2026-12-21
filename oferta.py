"""Modelo de uma oferta e formatação da mensagem no estilo dos grupos de promo."""

from dataclasses import dataclass
from html import escape

EMOJI_MARCA = "🔥"  # troque pelo emoji do Japa Ofertas que preferir


def _reais(valor: float) -> str:
    """76 -> 'R$76' | 76.9 -> 'R$76,90'"""
    if float(valor).is_integer():
        return f"R${int(valor)}"
    return f"R${valor:.2f}".replace(".", ",")


@dataclass
class Oferta:
    titulo: str            # chamada em destaque, ex.: "PEITA DA MASH"
    produto: str           # nome do produto
    preco_por: float
    link: str
    preco_de: float | None = None
    subtitulo: str = ""    # frase curta, ex.: "38 conto cada"
    cupom: str = ""        # ex.: "resgate o cupom de R$15 OFF" ou "cupom: OPAECONOMIZEI"
    foto_url: str = ""

    def mensagem(self) -> str:
        linhas = [f"<b>{escape(self.titulo.upper())}</b>"]
        if self.subtitulo:
            linhas.append(escape(self.subtitulo))
        linhas.append("")
        linhas.append(escape(self.produto))
        linhas.append("")

        if self.preco_de:
            linhas.append(
                f"De: <s>{_reais(self.preco_de)}</s> | "
                f"Por: <b>{_reais(self.preco_por)}</b> {EMOJI_MARCA}"
            )
        else:
            linhas.append(f"Por: <b>{_reais(self.preco_por)}</b> {EMOJI_MARCA}")

        if self.cupom:
            linhas.append(f"⚠️ <b>{escape(self.cupom)}</b>")

        linhas.append("")
        linhas.append(f"Link: {escape(self.link)}")
        return "\n".join(linhas)
