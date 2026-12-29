"""Pega nome, preços e foto do produto direto do link de afiliado.

Só funciona para o Mercado Livre: Amazon e Shopee mostram captcha para robôs,
então para elas você manda foto + texto livre.

O link meli.la abre o perfil social do afiliado, com o produto do link no
card em destaque ("card-featured"). É desse card que os dados saem.
"""

import json
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from verificador import _HEADERS


@dataclass
class DadosProduto:
    nome: str
    preco_por: float | None      # preço atual (o do Pix, quando houver desconto no Pix)
    preco_de: float | None       # preço antigo riscado
    foto_url: str = ""


def eh_mercado_livre(link: str) -> bool:
    dominio = urlparse(link).netloc.lower()
    return "meli.la" in dominio or "mercadoli" in dominio


def _texto_json(bruto: str) -> str:
    """Desfaz os escapes de JSON (ex.: \\u002F -> /)."""
    try:
        return json.loads(f'"{bruto}"')
    except json.JSONDecodeError:
        return bruto


def _ler_card_destaque(html: str) -> DadosProduto | None:
    inicio = html.find('"card-featured"')
    if inicio < 0:
        return None
    inicio = html.find('"polycards":[{', inicio)
    if inicio < 0:
        return None
    # O card vai até o começo do próximo card ("unique_id" seguinte).
    proximo = html.find('"unique_id"', html.find('"unique_id"', inicio) + 1)
    card = html[inicio: proximo if proximo > 0 else inicio + 20000]

    titulo = re.search(r'"type":"title","id":"title","title":\{"text":"((?:[^"\\]|\\.)*)"', card)
    if not titulo:
        return None
    atual = re.search(r'"current_price":\{"value":([\d.]+)', card)
    antigo = re.search(r'"previous_price":\{"value":([\d.]+)', card)
    foto = re.search(r'"pictures":\[\{"id":"([\w-]+)"', card)

    preco_por = float(atual.group(1)) if atual else None
    preco_de = float(antigo.group(1)) if antigo else None
    if preco_de is not None and preco_por is not None and preco_de <= preco_por:
        preco_de = None

    return DadosProduto(
        nome=_texto_json(titulo.group(1)),
        preco_por=preco_por,
        preco_de=preco_de,
        # -O.jpg = imagem original em JPG (o Telegram aceita melhor que .webp)
        foto_url=f"https://http2.mlstatic.com/D_NQ_NP_{foto.group(1)}-O.jpg" if foto else "",
    )


async def extrair(link: str) -> DadosProduto | None:
    """Devolve os dados do produto ou None se não deu para ler (aí o bot pede foto + texto)."""
    if not eh_mercado_livre(link):
        return None
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20, headers=_HEADERS) as cli:
            resp = await cli.get(link)
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    return _ler_card_destaque(resp.text)
