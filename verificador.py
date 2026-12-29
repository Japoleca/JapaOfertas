"""Confere, antes de postar, se o link de afiliado ainda está valendo.

Resultado:
  ATIVA         -> pode postar
  EXPIRADA      -> sinal claro de que o link morreu / anúncio encerrado (não posta)
  INDETERMINADO -> não deu para confirmar (captcha, site fora, rede). Posta mesmo assim,
                   para uma falha de checagem não travar a fila nem perder ofertas.

O que cada plataforma permite checar (testado em dez/2026):
  Mercado Livre: link meli.la inexistente dá 404; link válido abre o perfil social do
                 afiliado com o produto em destaque. Sem produto em destaque = encerrado.
  Amazon:        página do produto exige captcha para robôs. Só detecta link curto
                 (amzn.to) que caiu na página inicial.
  Shopee:        página do produto exige captcha para robôs. Só detecta link curto
                 que caiu em 'error_page' ou na página inicial.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

ATIVA, EXPIRADA, INDETERMINADO = "ativa", "expirada", "indeterminado"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9",
}


@dataclass
class Resultado:
    status: str
    motivo: str = ""


def _mercado_livre(url_final: str, html: str) -> Resultado:
    caminho = urlparse(url_final).path
    if "account-verification" in caminho:
        return Resultado(INDETERMINADO, "Mercado Livre pediu verificação")
    if caminho.startswith("/social/"):
        # Perfil do afiliado: o produto do link aparece no card em destaque
        # e no og:title ("Nome do produto - R$ 143,91").
        og = re.search(r'<meta property="og:title" content="([^"]*)"', html)
        if '"card-featured"' in html and og and "R$" in og.group(1):
            return Resultado(ATIVA)
        return Resultado(EXPIRADA, "o link de afiliado não mostra mais o produto")
    # Link direto de produto
    if re.search(r"schema\.org/(OutOfStock|Discontinued|SoldOut)", html):
        return Resultado(EXPIRADA, "anúncio sem estoque/encerrado")
    return Resultado(INDETERMINADO)


def _amazon(link: str, url_final: str) -> Resultado:
    origem, destino = urlparse(link), urlparse(url_final)
    if origem.netloc.endswith("amzn.to") and destino.path in ("", "/"):
        return Resultado(EXPIRADA, "link curto da Amazon caiu na página inicial")
    return Resultado(INDETERMINADO)


def _shopee(link: str, url_final: str) -> Resultado:
    destino = urlparse(url_final)
    if "error_page" in destino.path:
        return Resultado(EXPIRADA, "Shopee respondeu página de erro")
    if urlparse(link).path not in ("", "/") and destino.path in ("", "/"):
        return Resultado(EXPIRADA, "link da Shopee caiu na página inicial")
    return Resultado(INDETERMINADO)


async def verificar(link: str) -> Resultado:
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20, headers=_HEADERS) as cli:
            resp = await cli.get(link)
    except httpx.HTTPError as e:
        return Resultado(INDETERMINADO, f"não consegui abrir o link ({type(e).__name__})")

    if resp.status_code in (404, 410):
        return Resultado(EXPIRADA, f"link não existe mais (HTTP {resp.status_code})")

    url_final = str(resp.url)
    dominio = urlparse(url_final).netloc.lower() + " " + urlparse(link).netloc.lower()

    if "mercadoli" in dominio or "meli.la" in dominio:
        return _mercado_livre(url_final, resp.text)
    if "amazon." in dominio or "amzn.to" in dominio:
        return _amazon(link, url_final)
    if "shopee" in dominio or "shope.ee" in dominio:
        return _shopee(link, url_final)
    return Resultado(INDETERMINADO)
